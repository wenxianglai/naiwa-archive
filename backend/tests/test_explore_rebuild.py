from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Thread
from unittest.mock import patch

from PIL import Image

from app.main import create_app
from app.services import explore_rebuild
from app.services.explore_neighbors import ExploreIndex
from app.services.explore_rebuild import ExploreRebuild
from tests.stores import store
from tests.test_explore_neighbors import gallery


def configure(tmp_path, monkeypatch):
    models = tmp_path / "model files"
    for name in ("scripts/similar.py", "model/gallery.json", "model/similar.pt"):
        path = models / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.touch()
    monkeypatch.setenv("NAIWA_EXPLORE_MODELS", str(models))
    monkeypatch.setenv("NAIWA_EXPLORE_PYTHON", "model-python")
    return models


def test_real_app_only_enables_automatic_index_for_real_gallery(tmp_path):
    assert create_app().state.explore_rebuild is not None
    assert create_app(demo=True).state.explore_rebuild is None
    with store(tmp_path) as engine:
        assert create_app(engine=engine).state.explore_rebuild is None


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


def test_failed_rebuild_retries_after_cooldown(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    task = ExploreRebuild(tmp_path / "primary.db", tmp_path / "explore-features.db")
    now = 1.0
    monkeypatch.setattr(explore_rebuild, "monotonic", lambda: now)
    jobs = []

    def track(**kwargs):
        worker = Thread(**kwargs)
        jobs.append(worker)
        return worker

    with patch.object(explore_rebuild, "Thread", side_effect=track), \
            patch.object(explore_rebuild.subprocess, "run", side_effect=OSError) as run:
        task.ensure(tmp_path)
        jobs[0].join(5)
        task.ensure(tmp_path)
        assert run.call_count == 1
        now += explore_rebuild.RETRY_SECONDS
        task.ensure(tmp_path)
        jobs[1].join(5)
        assert run.call_count == 2


def test_missing_model_never_hides_previews_on_retry(tmp_path, monkeypatch):
    models = tmp_path / "empty"
    models.mkdir()
    monkeypatch.setenv("NAIWA_EXPLORE_MODELS", str(models))
    cache, recovery = tmp_path / "primary.db", tmp_path / "explore-features.db"
    rebuild = ExploreRebuild(cache, recovery)
    index = ExploreIndex(cache, recovery)
    previews = tmp_path / "320"
    previews.mkdir()
    for i in (1, 2):
        Image.new("RGB", (32, 32), "red").save(previews / f"{i}.png")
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
