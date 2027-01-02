"""临时图库和假模型验证后台任务，不连接真实图库。"""
from contextlib import contextmanager
from hashlib import sha256
import json
from threading import Event
from unittest.mock import Mock

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from admin.analysis import Analyzer
from admin.auto_review import AutoReview, BACKOFF, INTERVAL
from admin.inbox import count_waiting
from admin.opinions import ANSWERS, save_opinion
from admin.server import create_app
from app.services.ingest import Metadata, ingest
from scripts.inbox_files import review_lock
from tests.stores import store

VERSION = sha256(b"{}").hexdigest()


def photo(path, color):
    Image.new("RGB", (32, 24), color).save(path)
    return sha256(path.read_bytes()).hexdigest()


def ready(digest, path, *, background):
    assert background
    row = dict(digest=digest, review_version=VERSION, answer="no", tag=["变身"],
               series="形态变体", indexing=False)
    return dict(status="ready", row=row, indexing=False)


@pytest.fixture
def job(tmp_path):
    inbox, root = tmp_path / "inbox", tmp_path / "library"
    inbox.mkdir()
    with store(root) as engine:
        (root / "crawl").mkdir(parents=True)
        (root / "crawl/review.json").write_bytes(b"{}")
        analyzer = Mock(spec=Analyzer, light_models=None)
        analyzer.request.side_effect = ready
        worker = AutoReview(root, inbox, engine, analyzer)
        worker.marker.touch()
        try:
            yield worker
        finally:
            worker.close()


def test_start_needs_model_and_regular_marker(job):
    job.marker.unlink()
    job.start()
    assert job.worker is None
    job.marker.mkdir()
    job.start()
    assert job.worker is None
    job.marker.rmdir()
    job.marker.touch()
    (job.root / "crawl/review.json").unlink()
    job.start()
    assert job.worker is None


def test_light_detector_never_runs_background_review(job, monkeypatch):
    monkeypatch.setenv("NAIWA_LIGHT_MODELS", str(job.root))
    job.analyzer = Analyzer(job.root, job.inbox)
    job.start()
    assert job.worker is None


def test_lifespan_starts_immediately_and_stops_during_pending(job, monkeypatch):
    photo(job.inbox / "新图.png", "red")
    called = Event()

    def pending(self, digest, path, *, background):
        if background:
            called.set()
        return {"status": "pending"}

    monkeypatch.setattr(Analyzer, "request", pending)
    app = create_app(job.root, inbox=job.inbox, engine=job.engine)
    with TestClient(app):
        assert called.wait(3)
    assert not (job.inbox / ANSWERS).exists()


def test_only_waiting_images_without_completed_opinion(job):
    inbox = job.inbox
    rejected = inbox / "退回/不是奶蛙"
    rejected.mkdir(parents=True)
    photo(rejected / "a.png", "blue")
    photo(inbox / "b.png", "red")
    ingest((inbox / "b.png").read_bytes(), Metadata(), job.root, job.engine)
    old = photo(inbox / "c.png", "green")
    save_opinion(inbox, dict(digest=old, answer="yes"))
    stale = photo(inbox / "d.png", "yellow")
    save_opinion(inbox, dict(digest=stale, answer="yes", review_version="old"))
    fresh = photo(inbox / "e.png", "pink")
    photo(inbox / "副本.png", "pink")
    failed = photo(inbox / "f.png", "orange")
    save_opinion(inbox, dict(digest=failed, answer="yes", review_version=VERSION))
    save_opinion(inbox, dict(digest=failed, answer="unsure"))
    before = {p: p.read_bytes() for p in inbox.rglob("*.png")}
    job._poll()
    job._poll()
    assert [call.args[0] for call in job.analyzer.request.call_args_list] == sorted([fresh, stale, old, failed])
    rows = [json.loads(line) for line in (inbox / ANSWERS).read_bytes().splitlines() if line]
    assert len(rows) == 8
    assert all(row["answer"] == "no" and row["tag"] == ["变身"] for row in rows[-4:])
    assert count_waiting(inbox, job.engine, job.root) == 4
    assert {p: p.read_bytes() for p in inbox.rglob("*.png")} == before


@pytest.fixture
def client(job):
    job.marker.unlink()
    app = create_app(job.root, inbox=job.inbox, engine=job.engine)
    with TestClient(app, base_url="http://127.0.0.1:8765", headers={"X-Naiwa-Admin": "1"}) as http:
        yield http


def test_listing_masks_only_stale_decisions(job, client):
    a = photo(job.inbox / "a.png", "green")
    b = photo(job.inbox / "b.png", "pink")
    c = photo(job.inbox / "c.png", "orange")
    save_opinion(job.inbox, dict(digest=a, answer="yes", review_version=VERSION))
    save_opinion(job.inbox, dict(digest=b, answer="yes", review_version="old",
                                 tag=["变身"], series="形态变体", copy_of=a))
    save_opinion(job.inbox, dict(digest=c, answer="no"))
    pictures = {p["digest"]: p for p in client.get("/inbox").json()["pictures"]}
    assert pictures[a]["model"]["answer"] == "yes"
    assert pictures[b]["model"] == dict(answer="unsure", tag=["变身"], series="形态变体")
    assert pictures[b]["twin"] == a
    assert pictures[c]["model"]["answer"] == "unsure"
    job.model.unlink()
    assert [p["model"]["answer"] for p in client.get("/inbox").json()["pictures"]] == ["yes", "yes", "no"]


def test_foreground_rechecks_version_before_saving(job, client, monkeypatch):
    digest = photo(job.inbox / "a.png", "green")

    @contextmanager
    def changed(inbox):
        with review_lock(inbox):
            job.model.write_bytes(b'{"revision":2}')
            yield

    result = dict(status="ready", row=dict(digest=digest, answer="yes", review_version=VERSION),
                  model=dict(answer="yes"), indexing=False)
    monkeypatch.setattr(Analyzer, "request", Mock(return_value=result))
    monkeypatch.setattr("admin.inbox.review_lock", changed)
    assert client.post(f"/inbox/{digest}/analyze").json() == {"status": "pending"}
    assert not (job.inbox / ANSWERS).exists()


@pytest.mark.parametrize("change", ["replace", "accept", "foreground", "model"])
def test_changed_during_inference(job, change):
    digest = photo(job.inbox / "a.png", "red")

    def request(key, path, *, background):
        if change == "replace":
            photo(path, "blue")
        elif change == "accept":
            ingest(path.read_bytes(), Metadata(), job.root, job.engine)
        elif change == "model":
            job.model.write_bytes(b'{"revision":2}')
        else:
            save_opinion(job.inbox, dict(digest=digest, answer="yes", review_version=VERSION))
        return ready(key, path, background=background)

    job.analyzer.request.side_effect = request
    job._poll()
    cache = job.inbox / ANSWERS
    if change == "foreground":
        assert json.loads(cache.read_bytes())["answer"] == "yes"
    else:
        assert not cache.exists()


def test_retry_rotates_past_failures_and_unfinished_index(job):
    digests = sorted(photo(job.inbox / f"{c}.png", c) for c in ("red", "green"))
    partial = ready(digests[1], None, background=True)
    partial["indexing"] = partial["row"]["indexing"] = True
    job.analyzer.request.side_effect = [
        {"status": "unavailable"}, partial, ready(digests[0], None, background=True),
        ready(digests[1], None, background=True),
    ]
    assert job._poll() == BACKOFF
    assert job._poll() == INTERVAL
    job._poll()
    job._poll()
    assert [call.args[0] for call in job.analyzer.request.call_args_list] == digests * 2
