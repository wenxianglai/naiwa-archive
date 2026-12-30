from hashlib import sha256
from pathlib import Path
from subprocess import CalledProcessError
from unittest.mock import patch

import numpy as np
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import ArchiveItem
from app.services.explore_dual import DualExploreIndex
from app.services.explore_features import (
    WIDTH, bind_version, precompute, read_features, save_features,
)
from app.services.ingest import Metadata, ingest
from tests.stores import store
from tests.test_ingest import sample

VERSION = sha256(b"both detectors").digest()


def key(i):
    return sha256(str(i).encode()).hexdigest()


def features(a, b):
    data = np.zeros((2, WIDTH), np.float32)
    data[0, a] = data[1, b] = 1
    return data


def gallery(engine, count):
    with Session(engine) as db, db.begin():
        db.add_all(ArchiveItem(id=i, sha256=key(i), extension="png", width=640, height=400, file_size=100)
                   for i in range(1, count + 1))


def test_dual_mode_only_for_configured_real_app(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIWA_EXPLORE_DUAL_DIR", str(tmp_path))
    app = create_app()
    assert isinstance(app.state.explore_index, DualExploreIndex)
    assert app.state.explore_rebuild is None
    assert create_app(demo=True).state.explore_index is None
    with store(tmp_path) as engine:
        assert create_app(engine=engine).state.explore_index is None


def test_union_and_replacement_are_keyed_by_digest(tmp_path):
    directory = tmp_path / "features"
    bind_version(directory, VERSION)
    for i, vectors in enumerate([features(0, 1), features(0, 2), features(1, 2), features(0, 2)], 1):
        save_features(directory, VERSION, key(i), vectors)
    expected = ({2: [1], 3: [2], 4: [1, 2, 3]}, 4, 4)
    with store(tmp_path) as engine, patch("app.services.explore_dual.run_model") as worker:
        gallery(engine, 4)
        index = DualExploreIndex(directory)
        assert index.snapshot(engine, tmp_path) == (expected, None)
        assert DualExploreIndex(directory).snapshot(engine, tmp_path) == (expected, None)
        save_features(directory, VERSION, key(5), features(4, 4))
        with Session(engine) as db, db.begin():
            db.get_one(ArchiveItem, 4).sha256 = key(5)
        assert index.snapshot(engine, tmp_path) == (({2: [1], 3: [2]}, 4, 4), None)
        worker.assert_not_called()


@pytest.mark.parametrize(("missing", "ready"), [(1, 0), (8, 6), (21, 16), (42, 40)])
def test_corrupt_feature_waits_for_repair_and_exposes_only_safe_prefix(tmp_path, missing, ready):
    directory = tmp_path / "features"
    bind_version(directory, VERSION)
    for i in range(1, 44):
        save_features(directory, VERSION, key(i), features(i, i))
    digest = key(44 - missing)
    path = directory / digest[:2] / digest
    path.write_bytes(path.read_bytes()[:-1])
    with store(tmp_path) as engine, patch("app.services.explore_dual.run_model") as worker:
        gallery(engine, 43)
        index = DualExploreIndex(directory)
        assert index.snapshot(engine, tmp_path) == (({}, 43, ready), list(range(43, 43 - ready, -1)))
        assert index._repair is not None
        index._repair.join(5)
        worker.assert_called_once()
        save_features(directory, VERSION, digest, features(0, 0))
        assert index.snapshot(engine, tmp_path) == (({}, 43, 43), None)


def test_mixed_versions_and_swapped_or_invalid_vectors_are_rejected(tmp_path):
    bind_version(tmp_path, VERSION)
    bind_version(tmp_path, VERSION)
    with pytest.raises(ValueError):
        bind_version(tmp_path, key(2).encode())
    for i in (1, 2):
        save_features(tmp_path, VERSION, key(i), features(i, i))
    first, second = [tmp_path / key(i)[:2] / key(i) for i in (1, 2)]
    first.write_bytes(second.read_bytes())
    assert read_features(tmp_path, VERSION, key(1)) is None
    assert read_features(tmp_path, b"other", key(2)) is None
    for bad in (np.zeros((2, WIDTH)), np.full((2, WIDTH), np.nan), np.zeros((1, WIDTH))):
        with pytest.raises(ValueError):
            save_features(tmp_path, VERSION, key(2), bad)
    restored = read_features(tmp_path, VERSION, key(2))
    assert restored is not None and np.array_equal(restored, features(2, 2))


def test_precompute_verifies_both_features_and_reuses_valid_files(tmp_path, monkeypatch):
    raw = sample()
    digest = sha256(raw).hexdigest()
    monkeypatch.setenv("NAIWA_EXPLORE_DUAL_DIR", str(tmp_path))
    with patch("app.services.explore_features.run_model") as run:
        with pytest.raises(OSError):
            precompute(raw, digest, "png")
        run.side_effect = CalledProcessError(1, "model")
        with pytest.raises(OSError):
            precompute(raw, digest, "png")
        bind_version(tmp_path, VERSION)
        save_features(tmp_path, VERSION, digest, features(1, 2))
        precompute(raw, digest, "png")
        assert run.call_count == 2


def test_postgres_import_checks_before_commit_and_skips_dry_runs_and_duplicates(tmp_path, monkeypatch):
    raw = sample()
    digest = sha256(raw).hexdigest()
    directory = tmp_path / "dual"
    monkeypatch.setenv("NAIWA_EXPLORE_DUAL_DIR", str(directory))
    with store(tmp_path) as engine, patch("app.services.explore_features.run_model") as run:
        if engine.dialect.name != "postgresql":
            assert ingest(raw, Metadata(), tmp_path, engine).status == "imported"
            run.assert_not_called()
            return

        def generate(script, args, env, **kwargs):
            assert Path(args[1]).read_bytes() == raw
            assert env["NAIWA_EXPLORE_DUAL_DIR"] == str(directory.resolve())
            bind_version(directory, VERSION)
            save_features(directory, VERSION, digest, features(3, 4))

        assert ingest(raw, Metadata(), tmp_path, engine, dry_run=True).status == "ready"
        run.assert_not_called()
        with pytest.raises(OSError):
            ingest(raw, Metadata(), tmp_path, engine)
        with Session(engine) as db:
            assert db.scalar(select(ArchiveItem)) is None
        assert not (tmp_path / "original").exists()
        run.side_effect = generate
        assert ingest(raw, Metadata(), tmp_path, engine, previous=sample((80, 90))).status == "imported"
        assert ingest(raw, Metadata(), tmp_path, engine).status == "duplicate"
        assert run.call_count == 2
