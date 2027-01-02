from hashlib import sha256
from pathlib import Path
from subprocess import CalledProcessError
import sys
from unittest.mock import patch

from fastapi.testclient import TestClient
import numpy as np
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from admin.server import create_app as create_admin
from app.main import create_app
from app.models import ArchiveItem
from app.services.explore_dual import DualExploreIndex
from app.services.explore_features import (
    WIDTH, bind_version, precompute, read_features, save_features,
)
from app.services.explore_neighbors import Result
from app.services.ingest import Metadata, ingest, lock_writes
from scripts import precompute_explore
from tests.gif_samples import gif_bytes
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


def test_demo_restore_ignores_configured_feature_directory(tmp_path, monkeypatch):
    with store(tmp_path) as engine:
        raw = sample()
        ingest(raw, Metadata(), tmp_path, engine)
        monkeypatch.setenv("NAIWA_EXPLORE_DUAL_DIR", str(tmp_path / "dual"))
        app = create_admin(tmp_path, engine=engine, inbox=tmp_path / "inbox", duplicate_review=False, demo=True)
        with TestClient(app, base_url="http://localhost", headers={"X-Naiwa-Admin": "1"}) as client, \
                patch("app.services.explore_features.run_model") as run:
            rows = [{"id": 1, "digest": sha256(raw).hexdigest(), "previous": {}}]
            for action in ("trash", "restore"):
                assert client.post("/batch", json={"action": action, "rows": rows}).is_success
            run.assert_not_called()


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


def test_dual_progress_skips_newest_and_cached_gifs_even_after_replacement(tmp_path):
    directory = tmp_path / "features"
    bind_version(directory, VERSION)
    # Number 9 has no feature. Number 7 still has stale features for its exact digest.
    for i in range(2, 9):
        save_features(directory, VERSION, key(i), features(0, 0))
    with store(tmp_path) as engine:
        gallery(engine, 9)
        with Session(engine) as db, db.begin():
            for i, frames in ((7, 1), (9, 2)):
                item = db.get_one(ArchiveItem, i)
                item.extension, item.frame_count, item.duration_ms = "gif", frames, 80
        index = DualExploreIndex(directory)
        with patch.object(index, "_repair_missing") as repair:
            (pairs, total, matched), ready = index.snapshot(engine, tmp_path)
            assert (total, matched, ready) == (7, 6, [8, 6, 5, 4, 3, 2])
            assert pairs[8] == [2, 3, 4, 5, 6] and 7 not in pairs
            repair.assert_called_once()
            save_features(directory, VERSION, key(1), features(1, 1))
            assert index.snapshot(engine, tmp_path) == ((pairs, 7, 7), None)
            with Session(engine) as db, db.begin():
                for i in (1, 2, 3, 4, 5, 6, 8):
                    item = db.get_one(ArchiveItem, i)
                    item.extension, item.duration_ms = "gif", 80
            with patch("app.services.explore_dual.read_version") as read:
                assert index.snapshot(engine, tmp_path) == (({}, 0, 0), None)
                read.assert_not_called()
            repair.assert_called_once()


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
        assert worker.call_args.args[1] == ["--visible-only"]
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


@pytest.fixture
def library(tmp_path, monkeypatch):
    with store(tmp_path) as engine:
        monkeypatch.setattr(precompute_explore, "database", lambda: engine)
        monkeypatch.setattr(precompute_explore, "storage_root", lambda: tmp_path)
        app = create_admin(tmp_path, engine=engine, inbox=tmp_path / "inbox", cloud=True)
        with TestClient(app, base_url="http://localhost", headers={"X-Naiwa-Admin": "1"}) as client:
            yield engine, client


def test_dual_backfill_skips_gifs_in_visible_hidden_and_reserved_media(tmp_path, library):
    engine, admin = library
    static, gif, new = sample((11, 11)), gif_bytes(), sample((12, 12))
    for raw in (static, gif, gif_bytes(frames=1), gif_bytes(marker=1)):
        ingest(raw, Metadata(), tmp_path, engine)
    merge = {"ids": [1, 2], "target_id": 1, "media_id": 2}
    revision = admin.post("/merges/preview", json=merge).json()["revision"]
    assert admin.post("/merges", json={**merge, "revision": revision, "operation_id": "gif"}).is_success
    headers = {"Content-Type": "application/octet-stream", "X-Previous-Digest": sha256(gif).hexdigest()}
    assert admin.put("/library/1/image", headers=headers, content=new).is_success
    rows = [{"id": 4, "digest": sha256(gif_bytes(marker=1)).hexdigest(), "previous": {}}]
    assert admin.post("/batch", json={"action": "trash", "rows": rows}).is_success
    assert [d for d, _ in precompute_explore.gallery(visible_only=True)] == [sha256(new).hexdigest()]
    assert [d for d, _ in precompute_explore.gallery()] == [sha256(raw).hexdigest() for raw in (new, static)]


def test_dual_backfill_and_direct_image_skip_gifs_without_loading_models(tmp_path, monkeypatch, library):
    engine, _ = library
    for frames in (1, 2):
        ingest(gif_bytes(frames=frames), Metadata(), tmp_path, engine)
    directory = tmp_path / "features"
    monkeypatch.setenv("NAIWA_EXPLORE_DUAL_DIR", str(directory))
    monkeypatch.setattr(precompute_explore, "model_directory", lambda: pytest.fail("no static pictures"))
    disguised = tmp_path / "disguised.png"
    disguised.write_bytes(gif_bytes(frames=1))
    for args in ([], ["--visible-only"], ["--image", str(disguised)], ["--image", str(tmp_path / "original/2.gif")]):
        monkeypatch.setattr(sys, "argv", ["precompute_explore.py", *args])
        precompute_explore.main()
    assert not directory.exists()


def test_failed_approval_keeps_picture_in_review_queue(tmp_path, monkeypatch, library):
    engine, admin = library
    if engine.dialect.name != "postgresql":
        pytest.skip("仅真实图库收录时启用双模型")
    raw = sample()
    digest = sha256(raw).hexdigest()
    headers = {"Content-Type": "application/octet-stream"}
    assert admin.post("/import", content=raw, headers=headers).status_code == 409
    assert admin.post("/inbox?name=test.png", content=raw, headers=headers).json()["state"] == "waiting"
    directory = tmp_path / "dual"
    monkeypatch.setenv("NAIWA_EXPLORE_DUAL_DIR", str(directory))
    with patch("app.services.explore_features.run_model", side_effect=CalledProcessError(1, "model")):
        response = admin.post(f"/inbox/{digest}/accept", json={})
        assert response.status_code == 503 and "探索页" in response.json()["detail"]
        assert not admin.get("/library").json()["items"]
        bind_version(directory, VERSION)
        save_features(directory, VERSION, digest, features(1, 2))
        assert admin.post(f"/inbox/{digest}/accept", json={}).is_success


def test_restoring_newest_keeps_all_eight_browsable_until_features_are_ready(tmp_path, monkeypatch, library):
    engine, admin = library
    originals = [sample((i, 10)) for i in range(1, 10)]
    digests = [sha256(raw).hexdigest() for raw in originals]
    for raw in originals:
        ingest(raw, Metadata(), tmp_path, engine)
    rows = [{"id": 9, "digest": digests[-1], "previous": {}}]
    assert admin.post("/batch", json={"action": "trash", "rows": rows}).is_success
    directory = tmp_path / "dual"
    monkeypatch.setenv("NAIWA_EXPLORE_DUAL_DIR", str(directory))
    bind_version(directory, VERSION)
    assert [key for key, _ in precompute_explore.gallery()] == [*reversed(digests[:-1]), digests[-1]]
    for i, (key, _) in enumerate(precompute_explore.gallery(visible_only=True)):
        save_features(directory, VERSION, key, features(i, i))

    index = DualExploreIndex(directory)
    monkeypatch.setattr(index, "_repair_missing", lambda root: pytest.fail("read-only API cannot infer"))
    before: tuple[Result, None] = (({}, 8, 8), None)
    assert index.snapshot(engine, tmp_path) == before
    restore = {"action": "restore", "rows": rows}
    with patch("app.services.explore_features.run_model", side_effect=CalledProcessError(1, "model")):
        response = admin.post("/batch", json=restore)
        assert response.status_code == 503 and "探索页" in response.json()["detail"]
    assert index.snapshot(engine, tmp_path) == before

    def generate(script, args, env, **kwargs):
        assert Path(args[1]).read_bytes() == originals[-1]
        assert index.snapshot(engine, tmp_path) == before
        save_features(directory, VERSION, digests[-1], features(8, 8))

    with patch("app.services.explore_features.run_model", side_effect=generate) as run:
        assert admin.post("/batch", json=restore).is_success
        assert index.snapshot(engine, tmp_path) == (({}, 9, 9), None)
        assert admin.post("/batch", json={"action": "trash", "rows": rows}).is_success
        assert admin.post("/batch", json=restore).is_success
        run.assert_called_once()


def test_restore_skips_pending_review_and_rechecks_digest_after_inference(tmp_path, monkeypatch, library):
    engine, admin = library
    rows: list[dict] = []
    for i in (1, 2):
        raw = sample((i, 10))
        ingest(raw, Metadata(), tmp_path, engine)
        rows.append({"id": i, "digest": sha256(raw).hexdigest(), "previous": {}})
    assert admin.post("/batch", json={"action": "trash", "rows": rows}).is_success
    with Session(engine) as db, db.begin():
        db.get_one(ArchiveItem, 2).review_pending = True
    directory = tmp_path / "dual"
    monkeypatch.setenv("NAIWA_EXPLORE_DUAL_DIR", str(directory))
    bind_version(directory, VERSION)
    assert [key for key, _ in precompute_explore.gallery()] == [rows[0]["digest"]]
    restore = {"action": "restore", "rows": rows}
    with patch("app.services.explore_features.run_model") as run:
        assert admin.post("/batch", json=restore).status_code == 409
        run.assert_not_called()
    with Session(engine) as db, db.begin():
        db.get_one(ArchiveItem, 2).review_pending = False

    def generate(script, args, env, **kwargs):
        lock.assert_not_called()
        digest = sha256(Path(args[1]).read_bytes()).hexdigest()
        save_features(directory, VERSION, digest, features(1, 1))
        if digest == rows[1]["digest"]:
            with Session(engine) as db, db.begin():
                db.get_one(ArchiveItem, 2).sha256 = key(22)

    with patch("admin.manage.lock_writes", wraps=lock_writes) as lock, \
            patch("app.services.explore_features.run_model", side_effect=generate) as run:
        assert admin.post("/batch", json=restore).status_code == 409
        assert run.call_count == 2
    assert not admin.get("/library").json()["items"]


@pytest.mark.parametrize("resolution", ["before", "current"])
def test_undo_prepares_final_media_including_replaced_borrowed_original(tmp_path, monkeypatch, library, resolution):
    engine, admin = library
    originals = [sample((i, 10)) for i in (1, 2, 3)]
    first, second, new = [sha256(raw).hexdigest() for raw in originals]
    for raw in originals[:2]:
        ingest(raw, Metadata(), tmp_path, engine)
    merge = {"ids": [1, 2], "target_id": 1, "media_id": 2}
    revision = admin.post("/merges/preview", json=merge).json()["revision"]
    assert admin.post("/merges", json={**merge, "revision": revision, "operation_id": "merge"}).is_success
    headers = {"Content-Type": "application/octet-stream", "X-Previous-Digest": second}
    assert admin.put("/library/1/image", headers=headers, content=originals[2]).is_success

    directory = tmp_path / "dual"
    monkeypatch.setenv("NAIWA_EXPLORE_DUAL_DIR", str(directory))
    bind_version(directory, VERSION)
    assert {key for key, _ in precompute_explore.gallery()} == {first, second, new}
    assert [key for key, _ in precompute_explore.gallery(visible_only=True)] == [new]
    save_features(directory, VERSION, new, features(3, 3))
    path = "/merges/1/undo"
    undo = {"resolve": {"media": resolution}}
    with patch("app.services.explore_features.run_model", side_effect=CalledProcessError(1, "model")) as run:
        preview = admin.post(path + "/preview", json=undo).json()
        run.assert_not_called()
        body = {**undo, "revision": preview["revision"], "operation_id": "undo"}
        assert admin.post(path, json=body).status_code == 503
    index = DualExploreIndex(directory)
    monkeypatch.setattr(index, "_repair_missing", lambda root: pytest.fail("read-only API cannot infer"))
    assert index.snapshot(engine, tmp_path) == (({}, 1, 1), None)
    generated: set[str] = set()

    def generate(script, args, env, **kwargs):
        lock.assert_not_called()
        digest = sha256(Path(args[1]).read_bytes()).hexdigest()
        generated.add(digest)
        save_features(directory, VERSION, digest, features(len(generated), len(generated)))

    with patch("admin.merges.lock_writes", wraps=lock_writes) as lock, \
            patch("app.services.explore_features.run_model", side_effect=generate):
        result = admin.post(path, json=body)
        assert result.is_success
        assert generated == ({first, second} if resolution == "before" else {second})
        assert index.snapshot(engine, tmp_path) == (({}, 2, 2), None)
        assert admin.post(path, json=body).json() == result.json()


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
