"""按文件大小模拟模型打分，测试环境无需安装 PyTorch。"""
import re
import sqlite3
import sys
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from struct import pack
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ArchiveItem, SimilarMeme
from app.services.explore_neighbors import ExploreIndex
from app.services.ingest import Metadata, ingest
from scripts import find_similar
from scripts.export_contract import DOCS
from tests.gif_samples import gif_bytes
from tests.stores import store

BACKEND = Path(__file__).resolve().parents[1]
PICTURES = [(DOCS / "mock/images" / name).read_bytes() for name in ("1.jpg", "2.png", "3.jpg", "4.png", "5.jpg")]


class Column(list):
    """模拟模型数组按行取值。"""

    def __getitem__(self, rows):
        return Column(list.__getitem__(self, row) for row in rows)


class Model:
    def __init__(self):
        self.sizes = {"a waiting picture": 0}
        self.looked_at: list[str] = []

    def add(self, path, digest):
        size = len(path.read_bytes())
        if not size:
            raise ValueError("not a picture")
        self.sizes[digest] = size
        self.looked_at.append(digest)

    def load(self):
        return [*self.sizes], [*self.sizes], Column(self.sizes.values()), Column(self.sizes)

    def rank(self, index, file, theme, crop, count):
        names, _, sizes, _ = index
        others = [(abs(size - theme), name) for name, size in zip(names, sizes) if name != file]
        return [{"name": name} for _, name in sorted(others)[:count]]


class Library:
    def __init__(self, root, engine, monkeypatch):
        self.originals, self.engine, self.model = root / "original", engine, Model()
        for picture in PICTURES:
            ingest(picture, Metadata(), root, engine)
        self.model_file = root / "models/model/similar.pt"
        self.model_file.parent.mkdir(parents=True)
        self.model_file.touch()
        monkeypatch.setattr(sys, "argv", ["find_similar.py", "--models", str(root / "models")])
        monkeypatch.setattr(find_similar, "database", lambda: engine)
        monkeypatch.setattr(find_similar, "storage_root", lambda: root)
        monkeypatch.setattr(find_similar, "open_model", lambda models, looks: self.model)

    def change(self, picture, name, value):
        with Session(self.engine) as db, db.begin():
            setattr(db.get(ArchiveItem, picture), name, value)

    def stored(self):
        alike: dict[int, list[int]] = {}
        with Session(self.engine) as db:
            for row in db.scalars(select(SimilarMeme).order_by(SimilarMeme.meme_id, SimilarMeme.position)):
                alike.setdefault(row.meme_id, []).append(row.similar_id)
        return alike


@pytest.fixture
def library(tmp_path, monkeypatch):
    with store(tmp_path) as engine:
        yield Library(tmp_path, engine, monkeypatch)


def expected(*ids):
    def distance(a, b): return abs(len(PICTURES[a - 1]) - len(PICTURES[b - 1]))
    return {a: sorted((b for b in ids if b != a), key=lambda b: distance(a, b)) for a in ids}


def test_a_run_compares_the_pictures_on_display(library):
    (library.originals / "3.jpg").write_bytes(b"")
    (library.originals / "5.jpg").unlink()
    library.change(4, "deleted_at", func.now())
    assert find_similar.main() == 1
    assert library.stored() == expected(1, 2)
    assert len(library.model.looked_at) == 2

    # 恢复图片后只计算缺少的特征。
    (library.originals / "3.jpg").write_bytes(PICTURES[2])
    (library.originals / "5.jpg").write_bytes(PICTURES[4])
    library.change(4, "deleted_at", None)
    assert find_similar.main() == 0
    assert library.stored() == expected(1, 2, 3, 4, 5)
    assert len(library.model.looked_at) == 5


def test_gif_only_runs_need_no_model_and_keep_recovery(library, tmp_path, monkeypatch):
    assert find_similar.main() == 0
    assert library.stored()
    for i in range(1, 6):
        library.change(i, "deleted_at", func.now())
    for frames in (1, 2):
        ingest(gif_bytes(frames=frames), Metadata(), tmp_path, library.engine)
    monkeypatch.setattr(find_similar, "open_model", lambda *_: pytest.fail("no static pictures"))
    library.model_file.unlink()
    assert find_similar.main() == 0
    assert library.stored() == {}
    monkeypatch.setenv("NAIWA_EXPLORE_RECOVERY_DIR", str(tmp_path))
    monkeypatch.setenv("NAIWA_EXPLORE_CACHE", str(tmp_path / "primary.db"))
    backup = tmp_path / "explore-features.db"
    backup.write_bytes(b"previous")
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--explore-only"])
    assert find_similar.main() == 0
    assert backup.read_bytes() == b"previous"


def test_mislabeled_gif_never_enters_similarity_model(library):
    (library.originals / "2.png").write_bytes(gif_bytes(frames=1))
    assert find_similar.main() == 1
    assert len(library.model.looked_at) == 4
    assert library.stored() == expected(1, 3, 4, 5)


def test_wrong_cache_digest_is_not_ranked(library, monkeypatch):
    def mismatched(load=library.model.load):
        names, files, themes, crops = load()
        digest = sha256(PICTURES[0]).hexdigest()
        if digest in files:
            files[files.index(digest)] = "other"
        return names, files, themes, crops

    monkeypatch.setattr(library.model, "load", mismatched)
    assert find_similar.main() == 0
    assert library.stored() == expected(2, 3, 4, 5)


@pytest.mark.parametrize("fault", [None, "missing", "wrong_digest", "invalid_vector", "automatic", "late_snapshot", "late_cache"])
def test_explore_only_publishes_complete_features_without_writing_rankings(library, tmp_path, monkeypatch, fault):
    backup = tmp_path / "explore-features.db"
    primary = tmp_path / "absent.db"
    monkeypatch.setenv("NAIWA_EXPLORE_RECOVERY_DIR", str(tmp_path))
    monkeypatch.setenv("NAIWA_EXPLORE_CACHE", str(primary))
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--explore-only"])
    automatic = fault in ("automatic", "late_snapshot", "late_cache")
    if automatic:
        sys.argv.append("--if-missing")
        monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(set_num_threads=lambda n: None))
    else:
        backup.write_bytes(b"previous snapshot")

    def model(models, path):
        class Features:
            def add(self, original, digest):
                if fault == "missing":
                    raise OSError()
                if fault == "late_snapshot":
                    backup.write_bytes(b"newer snapshot")
                if fault == "late_cache":
                    primary.write_bytes(b"restored")
                data = b"bad" if fault == "invalid_vector" else pack("ff", 1, 0)
                with closing(sqlite3.connect(path)) as db:
                    db.execute("CREATE TABLE IF NOT EXISTS pictures (name TEXT, id TEXT, version TEXT, theme BLOB)")
                    db.execute("INSERT INTO pictures VALUES (?, ?, 'v1', ?)",
                               (digest, "other" if fault == "wrong_digest" else digest, data))
                    db.commit()
        return Features()

    monkeypatch.setattr(find_similar, "open_model", model)
    assert find_similar.main() == (2 if fault and not automatic else 0)
    assert library.stored() == {}
    if fault == "late_cache":
        assert primary.read_bytes() == b"restored"
        assert not backup.exists()
        return
    assert not primary.exists()
    if fault == "late_snapshot":
        assert backup.read_bytes() == b"newer snapshot"
    elif fault and not automatic:
        assert backup.read_bytes() == b"previous snapshot"
    else:
        with closing(sqlite3.connect(backup)) as db:
            assert db.execute("SELECT COUNT(*) FROM pictures").fetchone() == (5,)


@pytest.mark.parametrize("broken", [False, True])
@pytest.mark.parametrize("early", [False, True])
def test_only_verified_newest_batches_are_visible_during_rebuild(library, tmp_path, monkeypatch, broken, early):
    if early:
        ingest(gif_bytes(frames=1), Metadata(), tmp_path, library.engine)
        ingest(gif_bytes(), Metadata(), tmp_path, library.engine)
    backup = tmp_path / "explore-features.db"
    primary = tmp_path / "absent.db"
    monkeypatch.setenv("NAIWA_EXPLORE_RECOVERY_DIR", str(tmp_path))
    monkeypatch.setenv("NAIWA_EXPLORE_CACHE", str(primary))
    monkeypatch.setattr(find_similar, "EXPLORE_BATCH", 4 if early else 2)
    if early:
        monkeypatch.setattr(find_similar, "FIRST_SCREEN", (1, 2))
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(set_num_threads=lambda n: None))
    index = ExploreIndex(primary, backup)
    observed = []

    def model(models, path):
        def add(original, digest):
            assert original.suffix != ".gif"
            assert not backup.exists()
            (pairs, total, matched), ready = index.snapshot(library.engine, tmp_path, rebuilding=True)
            observed.append(ready)
            assert total == 5 and ready is not None and matched == len(ready)
            assert pairs == {i: sorted(j for j in ready if j < i) for i in ready if i > min(ready)}
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE IF NOT EXISTS pictures (name TEXT, id TEXT, version TEXT, theme BLOB)")
                db.execute("INSERT INTO pictures VALUES (?, ?, 'v1', ?)",
                           (digest, "wrong" if broken and len(observed) == 3 else digest, pack("ff", 1, 0)))
                db.commit()
        return SimpleNamespace(add=add)

    monkeypatch.setattr(find_similar, "open_model", model)
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--explore-only", "--if-missing"])
    assert find_similar.main() == (2 if broken else 0)
    assert observed == [[], [5] if early else [], [5, 4], [5, 4]] + ([] if broken else [[5, 4, 3, 2]])
    assert not backup.with_suffix(".building.db").exists()
    assert not primary.exists()
    (pairs, total, matched), ready = index.snapshot(library.engine, tmp_path, rebuilding=True)
    if broken:
        assert not backup.exists()
        assert (pairs, total, matched, ready) == ({}, 5, 0, None)
    else:
        assert ready is None and total == matched == 5 and pairs[5] == [1, 2, 3, 4]


def test_concurrent_startup_and_existing_files_skip_extraction(library, tmp_path, monkeypatch):
    monkeypatch.setenv("NAIWA_EXPLORE_RECOVERY_DIR", str(tmp_path))
    primary = tmp_path / "primary.db"
    monkeypatch.setenv("NAIWA_EXPLORE_CACHE", str(primary))
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--explore-only", "--if-missing"])
    with closing(sqlite3.connect(tmp_path / "explore-features.lock.db")) as lock:
        lock.execute("BEGIN IMMEDIATE")
        assert find_similar.main() == 0
    for path in (primary, tmp_path / "explore-features.db"):
        path.touch()
        assert find_similar.main() == 0
        path.unlink()
    assert not library.model.looked_at


def test_a_picture_that_was_replaced_during_a_run_is_left_out(library, monkeypatch):
    def load(real=library.model.load):
        library.change(2, "sha256", "0" * 64)
        return real()

    monkeypatch.setattr(library.model, "load", load)
    assert find_similar.main() == 0
    assert library.stored() == expected(1, 3, 4, 5)


@pytest.mark.parametrize("fault, code", [
    (KeyboardInterrupt(), 130), (sqlite3.DatabaseError("file is not a database"), 2), (PermissionError("denied"), 2)])
def test_a_run_that_stops_keeps_the_last_result(library, monkeypatch, fault, code):
    assert find_similar.main() == 0

    def load():
        raise fault

    monkeypatch.setattr(library.model, "load", load)
    assert find_similar.main() == code
    assert library.stored() == expected(1, 2, 3, 4, 5)


def test_a_run_without_originals_or_a_model_keeps_the_last_result(library):
    assert find_similar.main() == 0
    library.model.sizes.clear()
    for original in library.originals.iterdir():
        original.unlink()
    assert find_similar.main() == 2
    library.model_file.unlink()
    assert find_similar.main() == 2
    assert library.stored() == expected(1, 2, 3, 4, 5)


def test_the_script_uses_the_versions_of_the_backend():
    header = (BACKEND / "scripts/find_similar.py").read_text(encoding="utf-8").split("# ///\n")[0]
    listed = dict(re.findall(r'"([^"=]+)==([^"]+)"', header))
    backend = dict(line.split("==") for line in (BACKEND / "requirements.txt").read_text(encoding="utf-8").split())
    shared = listed.keys() & backend.keys()
    assert {name: listed[name] for name in shared} == {name: backend[name] for name in shared}
    assert "sqlalchemy" in shared
