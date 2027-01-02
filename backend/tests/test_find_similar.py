"""按文件大小模拟模型打分，测试环境无需安装 PyTorch。"""
from pathlib import Path
import re
import sqlite3
import sys

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ArchiveItem, SimilarMeme
from app.schemas.archive import SearchQuery
from app.services.archive import Archive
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


@pytest.mark.parametrize("frames", [1, 2])
def test_newest_gif_is_browsable_without_blocking_static_neighbors(library, tmp_path, frames):
    gif = ingest(gif_bytes(frames=frames), Metadata(), tmp_path, library.engine)
    assert gif.id == 6
    assert find_similar.main() == 0
    assert library.stored() == expected(1, 2, 3, 4, 5)
    assert len(library.model.looked_at) == 5
    with Session(library.engine) as db:
        archive = Archive(db, tmp_path, None)
        latest = archive.search(SearchQuery(limit=1))
        assert latest.data[0].media_type == "gif" and latest.data[0].id == gif.id
        assert latest.total == 6 and latest.next_cursor
        older = archive.search(SearchQuery(limit=1, cursor=latest.next_cursor))
        assert older.data[0].media_type == "static" and older.data[0].id == 5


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
