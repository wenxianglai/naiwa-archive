from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from struct import pack
from threading import Event, Thread
from unittest.mock import patch

from PIL import Image
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import ArchiveItem
from app.services import explore_rebuild
from app.services.explore_neighbors import ExploreIndex
from app.services.explore_rebuild import ExploreRebuild
from tests.stores import store
from tests.test_explore_neighbors import gallery, populate


def configure(tmp_path, monkeypatch):
    models = tmp_path / "model files"
    for name in ("scripts/similar.py", "model/gallery.json", "model/similar.pt"):
        path = models / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.touch()
    monkeypatch.setenv("NAIWA_EXPLORE_MODELS", str(models))
    monkeypatch.setenv("NAIWA_EXPLORE_PYTHON", "model-python")
    return models


def make_previews(root):
    previews = root / "320"
    previews.mkdir()
    for i in (1, 2):
        Image.new("RGB", (32, 32), "red").save(previews / f"{i}.png")


def test_real_app_only_enables_automatic_index_for_real_gallery(tmp_path):
    assert create_app().state.explore_rebuild is not None
    assert create_app(demo=True).state.explore_rebuild is None
    with store(tmp_path) as engine:
        assert create_app(engine=engine).state.explore_rebuild is None


def test_gif_only_startup_does_not_launch_or_delay_the_first_static_rebuild(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    cache, recovery = tmp_path / "primary.db", tmp_path / "recovery.db"
    task = ExploreRebuild(cache, recovery)
    with store(tmp_path) as engine, patch.object(explore_rebuild, "Thread") as worker:
        assert not task.ensure(tmp_path, engine=engine)
        with Session(engine) as db, db.begin():
            db.add(ArchiveItem(id=2, sha256="2", extension="gif", duration_ms=80,
                               width=200, height=200, file_size=100))
        assert not task.ensure(tmp_path, engine=engine)
        worker.assert_not_called()
        gallery(engine, 1)
        assert task.ensure(tmp_path, engine=engine)
        worker.assert_called_once()
        with patch.object(explore_rebuild, "Session") as session:
            assert task.ensure(tmp_path, engine=engine)
            recovery.touch()
            assert not task.ensure(tmp_path, engine=engine)
            session.assert_not_called()


def test_only_launch_once_when_both_files_are_missing(tmp_path, monkeypatch):
    models = configure(tmp_path, monkeypatch)
    cache, recovery = tmp_path / "primary.db", tmp_path / "snapshot/explore-features.db"
    task = ExploreRebuild(cache, recovery)
    entered, finish = Event(), Event()
    calls = []

    def run(command, **options):
        calls.append((command, options))
        entered.set()
        finish.wait(10)

    monkeypatch.setattr(explore_rebuild.subprocess, "run", run)
    for path in (cache, recovery):
        path.parent.mkdir(exist_ok=True)
        path.touch()
        assert not task.ensure(tmp_path)
        path.unlink()
    assert not calls
    try:
        with ThreadPoolExecutor(8) as workers:
            list(workers.map(task.ensure, [tmp_path] * 20))
        assert entered.wait(5)
        assert task.ensure(tmp_path)
        assert len(calls) == 1
        command, options = calls[0]
        assert command[0] == "model-python"
        assert command[-4:] == ["--models", str(models), "--explore-only", "--if-missing"]
        assert Path(options["env"]["NAIWA_EXPLORE_CACHE"]) == cache
        assert Path(options["env"]["NAIWA_EXPLORE_RECOVERY_DIR"]) == recovery.parent
        assert "default_transaction_read_only=on" in options["env"]["PGOPTIONS"]
    finally:
        finish.set()


def test_failed_launch_keeps_previews_across_retries_until_recovery(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    monkeypatch.setenv("NAIWA_EXPLORE_PYTHON", str(tmp_path / "missing-python"))
    cache, recovery = tmp_path / "primary.db", tmp_path / "explore-features.db"
    task = ExploreRebuild(cache, recovery)
    index = ExploreIndex(cache, recovery)
    make_previews(tmp_path)
    now = 0
    monkeypatch.setattr(explore_rebuild, "monotonic", lambda: now)
    jobs = []

    def track(**kwargs):
        worker = Thread(**kwargs)
        jobs.append(worker)
        return worker

    def ensure():
        rebuilding = task.ensure(tmp_path)
        jobs[-1].join(5)
        assert not jobs[-1].is_alive()
        return rebuilding

    monkeypatch.setattr(explore_rebuild, "Thread", track)
    with store(tmp_path) as engine:
        gallery(engine, 2)
        assert ensure()  # API 启动时首次尝试重建。
        for now, attempts in [(30, 1), (300, 2), (301, 2), (600, 3), (601, 3)]:
            assert index.snapshot(engine, tmp_path, rebuilding=ensure()) == (({2: [1]}, 2, 0), None)
            assert len(jobs) == attempts

        # 子进程正常退出后，仍需等持锁的进程发布恢复文件。
        now = 900
        with patch.object(explore_rebuild, "run_model") as run:
            assert ensure()
            run.assert_called_once()
        assert index.snapshot(engine, tmp_path, rebuilding=ensure()) == (({2: [1]}, 2, 0), None)
        populate(recovery, [("1", "v1", pack("ff", 1, 0)), ("2", "v1", pack("ff", 0, 1))])
        assert not task.ensure(tmp_path)
        assert index.snapshot(engine, tmp_path) == (({}, 2, 2), None)


def test_missing_model_never_hides_previews_on_retry(tmp_path, monkeypatch):
    models = tmp_path / "empty"
    models.mkdir()
    monkeypatch.setenv("NAIWA_EXPLORE_MODELS", str(models))
    cache, recovery = tmp_path / "primary.db", tmp_path / "explore-features.db"
    rebuild = ExploreRebuild(cache, recovery)
    index = ExploreIndex(cache, recovery)
    make_previews(tmp_path)
    now = 0
    monkeypatch.setattr(explore_rebuild, "monotonic", lambda: now)
    with store(tmp_path) as engine, patch.object(explore_rebuild, "Thread") as worker:
        gallery(engine, 2)
        for now in (0, 30, 300, 301):
            rebuilding = rebuild.ensure(tmp_path)
            assert index.snapshot(engine, tmp_path, rebuilding=rebuilding) == (({2: [1]}, 2, 0), None)
        worker.assert_not_called()
        configure(tmp_path, monkeypatch)
        now = 600
        assert rebuild.ensure(tmp_path)
        worker.assert_called_once()


def test_other_worker_holds_lock_until_publication(tmp_path, monkeypatch):
    models = configure(tmp_path, monkeypatch)
    recovery = tmp_path / "explore-features.db"
    task = ExploreRebuild(tmp_path / "primary.db", recovery)
    with patch.object(explore_rebuild.subprocess, "run"):
        task._run(tmp_path, models)
    assert task.ensure(tmp_path)
    recovery.touch()
    assert not task.ensure(tmp_path)
