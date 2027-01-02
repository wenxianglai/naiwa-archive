"""云端审核只使用临时图库、合成图片和模拟的已核验身份。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from threading import Event, Lock
from unittest.mock import Mock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from admin import inbox, manage, model_review
from admin.server import create_app
from app.services.ingest import Metadata, ingest
from tests.stores import store

API = "/model-review"
OPERATOR = {"Test-Identity": "operator"}
WORKER = {"Test-Identity": "worker"}
RAW = {"Content-Type": "application/octet-stream"}
SUGGESTION = dict(answer="no", tag=["打招呼"], series="合影", name="新朋友", version="012345abcdef")


@contextmanager
def site(root, *, cloud=True):
    with store(root) as engine:
        app = create_app(root, engine=engine, inbox=root / "inbox", cloud=cloud)
        app.state.engine = engine

        @app.middleware("http")
        async def identity(request, call_next):
            if role := request.headers.get("Test-Identity"):
                request.state.model_operator = role in ("operator", "worker")
                request.state.model_worker = role in ("worker", "device-only")
            return await call_next(request)

        with TestClient(app, base_url="http://127.0.0.1", headers={"X-Naiwa-Admin": "1"}) as client:
            yield client


@pytest.fixture
def client(tmp_path):
    with site(tmp_path) as admin:
        yield admin


def photo(color="red", kind="PNG"):
    data = BytesIO()
    Image.new("RGB", (20, 14), color).save(data, kind)
    return data.getvalue()


def upload(client, raw):
    response = client.post("/inbox?name=test.png", content=raw, headers=RAW)
    assert response.json()["state"] == "waiting"
    return response.json()["digest"]


def start(client, *digests):
    return client.post(API + "/start", headers=OPERATOR, json={"digests": digests})


def poll(client):
    return client.post(API + "/claim", headers=WORKER)


def claim(client, digest):
    response = poll(client)
    assert response.status_code == 200
    assert response.headers["x-naiwa-digest"] == digest == sha256(response.content).hexdigest()
    assert response.headers["content-type"] == ("image/png" if response.content.startswith(b"\x89") else "image/jpeg")
    return response.headers["x-naiwa-lease"]


def finish(client, digest, lease, suggestion=SUGGESTION, headers=WORKER):
    return client.post(API + "/result", headers=headers,
                       json={"digest": digest, "lease": lease, "suggestion": suggestion})


def test_permissions_and_no_cloud_inference(tmp_path):
    with patch("admin.server.AutoReview.start") as auto, patch("admin.server.Analyzer.request") as ask, \
            site(tmp_path) as client:
        key = upload(client, photo())
        assert not client.get("/inbox").json().get("allow_local_analysis")
        assert client.post(f"/inbox/{key}/analyze", headers=WORKER).status_code == 403
        assert not auto.called and not ask.called
        spoof = {"Cf-Access-Authenticated-User-Email": "operator@example.test", "X-Naiwa-Model-Key": "a" * 64}
        for headers in [spoof, {"Test-Identity": "device-only"}, OPERATOR]:
            if headers != OPERATOR:
                assert not client.get(API, headers=headers).json()["operator"]
                assert client.post(API + "/start", headers=headers, json={"digests": [key]}).status_code == 403
            assert client.post(API + "/claim", headers=headers).status_code == 403
            assert finish(client, key, "a" * 32, headers=headers).status_code == 403
        assert client.get(API, headers=OPERATOR).json() == dict(
            operator=True, connected=False, jobs={}, results={}, inbox_revision=client.get("/inbox").json()["inbox_revision"])
        assert start(client, key).status_code == 409
        with patch("admin.inbox.review_lock", side_effect=AssertionError), \
                patch("admin.inbox._scan", side_effect=AssertionError):
            assert poll(client).status_code == 204
            assert client.get(API).json()["connected"]
    with site(tmp_path, cloud=False) as local:
        assert local.get("/inbox").json()["allow_local_analysis"]
        assert not local.get(API, headers=WORKER).json()["operator"]
        assert start(local, key).status_code == poll(local).status_code == 403


def test_other_admins_only_refresh_the_list_when_membership_changes(client):
    def revision():
        current = client.get(API).json()["inbox_revision"]
        assert current == client.get("/inbox").json()["inbox_revision"]
        return current

    empty = revision()
    key = upload(client, photo())
    added = revision()
    assert added != empty
    assert upload(client, photo()) == key
    poll(client)
    assert start(client, key).status_code == 200
    assert finish(client, key, claim(client, key)).status_code == 204
    assert revision() == added
    assert client.put(f"/inbox/{key}", json={"reason": "带广告"}).status_code == 200
    rejected = revision()
    assert rejected != added
    assert client.put(f"/inbox/{key}", json={}).status_code == 200
    restored = revision()
    assert restored != rejected
    assert client.post(f"/inbox/{key}/accept", json={}).status_code == 200
    assert revision() != restored


def test_upload_publishes_revision_only_after_write(client, monkeypatch):
    before = client.get(API).json()["inbox_revision"]
    writing, scanned = Event(), Event()
    write, scan = inbox._write, inbox._scan

    def pause_write(*args):
        writing.set()
        assert scanned.wait(10)
        return write(*args)

    def observe_scan(*args, **kwargs):
        entries = scan(*args, **kwargs)
        if writing.is_set():
            scanned.set()
        return entries

    monkeypatch.setattr(inbox, "_write", pause_write)
    monkeypatch.setattr(inbox, "_scan", observe_scan)
    with ThreadPoolExecutor(max_workers=1) as pool:
        sending = pool.submit(upload, client, photo())
        assert writing.wait(10)
        snapshot = client.get("/inbox").json()
        key = sending.result(timeout=10)
    assert snapshot["pictures"] == []
    assert snapshot["inbox_revision"] == before
    current = client.get("/inbox").json()
    assert current["pictures"][0]["digest"] == key
    assert current["inbox_revision"] != before
    assert client.get(API).json()["inbox_revision"] == current["inbox_revision"]


def test_failed_and_mismatched_upload_do_not_publish_revision(client):
    before = client.get(API).json()["inbox_revision"]
    raw = photo()
    with patch("admin.inbox._write", side_effect=HTTPException(409, "write failed")):
        assert client.post("/inbox?name=test.png", content=raw, headers=RAW).status_code == 409
    assert client.get(API).json()["inbox_revision"] == before
    expected = sha256(raw).hexdigest()
    params = {"name": "test.png", "expected_digest": expected, "operation_id": "fixed"}
    assert client.post("/inbox", params=params, content=photo("blue"), headers=RAW).status_code == 409
    assert client.get("/inbox").json()["pictures"] == []
    assert client.get(API).json()["inbox_revision"] == before
    added = client.post("/inbox", params=params, content=raw, headers=RAW).json()
    assert added["added"] and added["digest"] == expected
    after = client.get(API).json()["inbox_revision"]
    assert after != before
    assert client.post("/inbox", params=params, content=raw, headers=RAW).json() == added
    assert client.get(API).json()["inbox_revision"] == after


def block_read(monkeypatch, path, *, cold=True):
    if cold:
        inbox._forget(path)
    read = Path.read_bytes

    def unavailable(file):
        if file == path:
            raise PermissionError
        return read(file)

    monkeypatch.setattr(Path, "read_bytes", unavailable)


def test_initial_partial_scan_does_not_permanently_hide_saved_suggestions(tmp_path, monkeypatch):
    with site(tmp_path) as client:
        first, second = upload(client, photo()), upload(client, photo("blue"))
        poll(client)
        assert start(client, first, second).status_code == 200
        for key in (first, second):
            assert finish(client, key, claim(client, key)).status_code == 204
    with site(tmp_path) as restarted:
        with monkeypatch.context() as failure:
            block_read(failure, tmp_path / "inbox/test.png")
            assert restarted.get(API).json()["results"] == {second: SUGGESTION}
        assert restarted.get(API).json()["results"] == {first: SUGGESTION, second: SUGGESTION}


@pytest.mark.parametrize("fault_at", ["start", "result", "claim"])
def test_unreadable_accepted_copy_does_not_block_other_pictures(client, tmp_path, monkeypatch, fault_at):
    accepted = upload(client, photo())
    assert client.post(f"/inbox/{accepted}/accept", json={}).status_code == 200
    first, second = upload(client, photo("blue")), upload(client, photo("green"))
    path = tmp_path / "inbox/test.png"
    poll(client)
    if fault_at == "start":
        block_read(monkeypatch, path)
    assert start(client, first, second).json() == {"queued": 2}
    lease = claim(client, first)
    if fault_at == "result":
        block_read(monkeypatch, path)
    assert finish(client, first, lease).status_code == 204
    if fault_at == "claim":
        block_read(monkeypatch, path)
    assert finish(client, second, claim(client, second)).status_code == 204
    assert client.get(API).json()["results"] == {first: SUGGESTION, second: SUGGESTION}
    assert start(client, accepted).status_code == 409


@pytest.mark.parametrize("cold", [True, False], ids=["scan", "verify"])
def test_unreadable_queue_head_is_skipped_but_stays_queued(client, tmp_path, monkeypatch, cold):
    monkeypatch.setattr(inbox, "_BATCH_SIZE", 1)
    first, second = upload(client, photo()), upload(client, photo("blue"))
    poll(client)
    assert start(client, first, second).json() == {"queued": 2}
    if cold:
        for path in (tmp_path / "inbox").glob("*.png"):
            inbox._forget(path)
    with monkeypatch.context() as failure:
        block_read(failure, tmp_path / "inbox/test.png", cold=False)
        assert finish(client, second, claim(client, second)).status_code == 204
        assert poll(client).status_code == 503
        assert client.get(API).json()["jobs"] == {first: "queued"}
    lease = claim(client, first)
    with monkeypatch.context() as failure:
        block_read(failure, tmp_path / "inbox/test.png", cold=cold)
        assert finish(client, first, lease).status_code == 503
        assert client.get(API).json()["jobs"] == {first: "running"}
    assert finish(client, first, lease).status_code == 204
    assert client.post(f"/inbox/{first}/accept", json={}).status_code == 200
    assert start(client, first).status_code == 409


@pytest.mark.parametrize("fault", ["directory", "entry", "stat", "file"])
def test_incomplete_scan_does_not_partially_enqueue(client, tmp_path, monkeypatch, fault):
    first, second = upload(client, photo()), upload(client, photo("blue"))
    poll(client)
    with monkeypatch.context() as failure:
        if fault == "directory":
            failure.setattr(os, "scandir", Mock(side_effect=PermissionError))
        elif fault == "entry":
            failure.setattr(inbox, "_is_picture", Mock(side_effect=PermissionError))
        elif fault == "stat":
            entries = inbox._listing(tmp_path / "inbox")
            entries[0] = Mock(path=entries[0].path, stat=Mock(side_effect=PermissionError))
            failure.setattr(inbox, "_listing", Mock(return_value=entries))
        else:
            block_read(failure, tmp_path / "inbox/test.png")
        assert start(client, second, first).status_code == 503
    assert client.get(API).json()["jobs"] == {}
    assert start(client, first, second).json() == {"queued": 2}


@pytest.mark.parametrize("fault", ["lock", "save", "read", "cold-read", "directory"])
def test_temporary_result_failure_preserves_lease(client, tmp_path, monkeypatch, fault):
    key = upload(client, photo())
    poll(client)
    start(client, key)
    lease = claim(client, key)

    busy = Mock(side_effect=PermissionError)
    with monkeypatch.context() as failure:
        if fault == "lock":
            failure.setattr(inbox, "review_lock", busy)
        elif fault == "directory":
            failure.setattr(os, "scandir", busy)
        elif fault == "save":
            failure.setattr(model_review.Queue, "_save", busy)
        else:
            block_read(failure, tmp_path / "inbox/test.png", cold=fault == "cold-read")
        assert finish(client, key, lease).status_code == 503
    status = client.get(API).json()
    assert status["jobs"] == {key: "running"} and not status["results"]
    assert finish(client, key, lease).status_code == 204
    assert finish(client, key, lease).status_code == 409
    assert client.get(API).json()["results"] == {key: SUGGESTION}


def test_storage_retry_does_not_extend_lease(client, monkeypatch):
    now = 0
    monkeypatch.setattr(model_review, "monotonic", lambda: now)
    key = upload(client, photo())
    poll(client)
    start(client, key)
    lease = claim(client, key)
    now = 299
    with patch.object(model_review.Queue, "_save", side_effect=OSError):
        assert finish(client, key, lease).status_code == 503
    assert not client.get(API).json()["connected"]
    now = 300
    assert finish(client, key, lease).status_code == 409
    assert client.get(API).json()["jobs"] == {key: "failed"}


def replacement(client):
    source, target = photo("yellow"), photo("blue")
    accepted = client.post(f"/inbox/{upload(client, source)}/accept", json={}).json()
    key = upload(client, target)
    poll(client)
    start(client, key)
    lease = claim(client, key)

    def replace(digest=sha256(source).hexdigest()):
        return client.put(f"/library/{accepted['id']}/image", content=target,
                          headers={**RAW, "X-Previous-Digest": digest})

    return key, lease, replace


def test_replace_clears_advice_only_after_commit(client):
    key, lease, replace = replacement(client)
    assert finish(client, key, lease).status_code == 204
    start(client, key)
    lease = claim(client, key)
    before = client.get(API).json()
    assert before["results"] == {key: SUGGESTION}
    assert replace("0" * 64).status_code == 409
    assert client.get(API).json() == before
    assert replace().status_code == 200
    after = client.get(API).json()
    assert after["jobs"] == after["results"] == {}
    assert before["inbox_revision"] != after["inbox_revision"] == client.get("/inbox").json()["inbox_revision"]
    assert finish(client, key, lease).status_code == 409


@pytest.mark.parametrize("replace_first", [False, True])
def test_replacement_and_result_serialize(tmp_path, monkeypatch, replace_first):
    held, contended, release = Event(), Event(), Event()
    lock = Lock()

    class ObservedLock:
        def __enter__(self):
            if lock.locked():
                contended.set()
            lock.acquire()

        def __exit__(self, *_):
            lock.release()

    monkeypatch.setattr(inbox, "Lock", ObservedLock)
    with site(tmp_path) as client:
        key, lease, replace = replacement(client)
        original = manage.publish if replace_first else model_review.Queue._save

        def paused(*args, **kwargs):
            held.set()
            assert release.wait(10)
            return original(*args, **kwargs)

        if replace_first:
            monkeypatch.setattr(manage, "publish", paused)
        else:
            monkeypatch.setattr(model_review.Queue, "_save", paused)

        def result():
            return finish(client, key, lease)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(replace if replace_first else result)
            try:
                assert held.wait(10)
                second = pool.submit(result if replace_first else replace)
                second.add_done_callback(lambda _: contended.set())
                assert contended.wait(10) and not second.done()
            finally:
                release.set()
            assert first.result(timeout=10).status_code == (200 if replace_first else 204)
            assert second.result(timeout=10).status_code == (409 if replace_first else 200)
        after = client.get(API).json()
        assert after["jobs"] == after["results"] == {}
        assert (tmp_path / f"inbox/.model-review/{key}.json").exists() is not replace_first


def test_results_survive_restart_but_leases_do_not(tmp_path):
    with site(tmp_path) as client:
        first = upload(client, photo())
        second = upload(client, photo("blue", "JPEG"))
        assert poll(client).status_code == 204
        assert start(client, first, second, first).json() == {"queued": 2}
        lease = claim(client, first)
        assert start(client, first, second).json() == {"queued": 0}
        assert client.get(API).json()["jobs"] == {first: "running", second: "queued"}
        assert finish(client, second, lease).status_code == 409
        assert finish(client, first, lease).status_code == 204
        assert finish(client, first, lease, None).status_code == 409
        pending = claim(client, second)
        assert poll(client).status_code == 204
        assert not (tmp_path / "inbox/.model.jsonl").exists()
        assert not client.get("/library").json()["items"]
    with site(tmp_path) as client:
        assert finish(client, second, pending).status_code == 409
        assert client.get(API).json() == dict(
            operator=False, connected=False, jobs={}, results={first: SUGGESTION},
            inbox_revision=client.get("/inbox").json()["inbox_revision"])
        pictures = {p["digest"]: p for p in client.get("/inbox").json()["pictures"]}
        assert pictures[first]["suggestion"] == SUGGESTION
        assert pictures[first]["model"] is None and "suggestion" not in pictures[second]
        assert all(p["state"] == "waiting" for p in pictures.values())
        assert client.post(f"/inbox/{first}/accept", json={"name": "人工标题"}).status_code == 200
        item, = client.get("/library").json()["items"]
        assert item["name"] == "人工标题" and not item["tag"] and not item["series"]
        assert not client.get(API).json()["results"]
        assert client.put(f"/inbox/{second}", json={"reason": "不合适"}).status_code == 200


@pytest.mark.parametrize("action", ["accept", "reject", "reject-undo", "undo-reupload", "import", "import-unreadable"])
def test_late_results_never_override_human_review(client, tmp_path, monkeypatch, action):
    raw = photo()
    added = client.post("/inbox?name=test.png", content=raw, headers=RAW).json()
    key = added["digest"]
    url = f"/inbox/{key}"
    poll(client)
    assert start(client, key).json()["queued"] == 1
    lease = claim(client, key)
    if action == "accept":
        assert client.post(url + "/accept", json={"tag": ["人工标签"]}).status_code == 200
    elif action in ("import", "import-unreadable"):
        headers = {**RAW, "X-Digest": key, "X-Metadata": "{}"}
        assert client.post("/import", headers=headers, content=raw).status_code == 409
        assert ingest(raw, Metadata(), tmp_path, client.app.state.engine).status == "imported"
        if action == "import-unreadable":
            block_read(monkeypatch, tmp_path / "inbox/test.png")
    elif action == "undo-reupload":
        body = {"digests": [key], "undo_tokens": {key: added["undo_token"]}}
        assert client.post("/inbox/undo", json=body).json()["removed"] == [key]
        assert upload(client, raw) == key
    else:
        assert client.put(url, json={"reason": "带广告"}).status_code == 200
        if action == "reject-undo":
            assert client.put(url, json={}).status_code == 200
    before = client.get("/inbox").json()["pictures"]
    assert finish(client, key, lease).status_code == 409
    assert client.get("/inbox").json()["pictures"] == before
    assert not client.get(API).json()["jobs"]
    assert not (tmp_path / "inbox/.model-review").exists()


@pytest.mark.parametrize("claimed", [False, True])
def test_replacement_with_same_stat_is_never_sent_or_annotated(client, tmp_path, claimed):
    before, after = photo().ljust(512, b"\0"), photo("green").ljust(512, b"\0")
    key = upload(client, before)
    poll(client)
    start(client, key)
    if claimed:
        lease = claim(client, key)
    file = tmp_path / "inbox/test.png"
    info = file.stat()
    file.write_bytes(after)
    os.utime(file, ns=(info.st_atime_ns, info.st_mtime_ns))
    if claimed:
        assert finish(client, key, lease).status_code == 409
    else:
        assert poll(client).status_code == 204
    picture, = client.get("/inbox").json()["pictures"]
    assert picture["digest"] == sha256(after).hexdigest() and "suggestion" not in picture
    assert not client.get(API).json()["jobs"]


def test_expiration_manual_retry_and_retention_on_failure(client, monkeypatch):
    now = 0
    monkeypatch.setattr(model_review, "monotonic", lambda: now)
    first, second = upload(client, photo()), upload(client, photo("green"))
    poll(client)
    start(client, first, second)
    expired = claim(client, first)
    now = 30
    assert not client.get(API).json()["connected"]
    assert start(client, first).status_code == 409
    now = 300
    assert finish(client, first, expired).status_code == 409
    status = client.get(API).json()
    assert not status["connected"] and status["jobs"] == {first: "failed", second: "failed"}
    assert poll(client).status_code == 204
    start(client, first)
    lease = claim(client, first)
    assert lease != expired and finish(client, first, expired).status_code == 409
    assert finish(client, first, lease).status_code == 204
    start(client, first)
    assert finish(client, first, claim(client, first), None).status_code == 204
    status = client.get(API).json()
    assert status["results"] == {first: SUGGESTION} and status["jobs"][first] == "failed"


def test_heartbeat_never_claims_work_or_extends_a_lease(client, monkeypatch):
    now = 0
    monkeypatch.setattr(model_review, "monotonic", lambda: now)
    first, second = upload(client, photo()), upload(client, photo("green"))
    url = API + "/heartbeat"
    assert client.post(url, headers=OPERATOR).status_code == 403
    assert start(client, first).status_code == 409
    assert client.post(url, headers=WORKER).status_code == 204
    assert start(client, first, second).json()["queued"] == 2
    lease = claim(client, first)
    now = 288
    assert client.post(url, headers=WORKER).status_code == 204
    status = client.get(API).json()
    assert status["connected"] and status["jobs"] == {first: "running", second: "queued"}
    now = 300
    assert client.post(url, headers=WORKER).status_code == 204
    assert finish(client, first, lease).status_code == 409
    assert client.get(API).json()["jobs"] == {first: "failed", second: "queued"}
    claim(client, second)


def test_bounds_atomic_selection_and_strict_results(client, monkeypatch):
    key, other = upload(client, photo()), upload(client, photo("blue"))
    poll(client)
    for keys in [[], [key] * 33, ["../file"], [key.upper()]]:
        assert start(client, *keys).status_code == 422
    assert start(client, key, "f" * 64).status_code == 409
    monkeypatch.setattr(model_review, "MAX_JOBS", 1)
    assert start(client, key, other).status_code == 429
    with patch.object(model_review, "MAX_IMAGE", 1):
        assert start(client, key).status_code == 413
        assert client.post(f"/inbox/{other}/accept", json={}).status_code == 200
    assert not client.get(API).json()["jobs"]
    start(client, key)
    lease = claim(client, key)
    invalid_results: list[dict[str, object]] = [
        {"answer": "pass"}, {"version": "local/path"}, {"name": "x" * 41}, {"tag": ["bad\0"]},
        {"tag": [str(n) for n in range(33)]}, {"accept": True},
    ]
    for invalid in invalid_results:
        assert finish(client, key, lease, {**SUGGESTION, **invalid}).status_code == 422
    assert finish(client, key, lease, None).status_code == 204
    fresh = upload(client, photo("green"))
    assert start(client, fresh).status_code == 200
    assert client.get(API).json()["jobs"] == {fresh: "queued"}


def test_slow_listing_cannot_erase_new_results(client, monkeypatch):
    key = upload(client, photo())
    assert client.get(API).json()["results"] == {}
    poll(client)
    start(client, key)
    lease = claim(client, key)
    read, resume = Event(), Event()
    load = model_review.Queue._load

    def slow_load(self, waiting):
        results = load(self, waiting)
        read.set()
        assert resume.wait(5)
        return results

    monkeypatch.setattr(model_review.Queue, "_load", slow_load)
    with ThreadPoolExecutor(max_workers=1) as pool:
        listing = pool.submit(client.get, "/inbox")
        try:
            assert read.wait(5)
            assert finish(client, key, lease).status_code == 204
        finally:
            resume.set()
        assert listing.result().json()["pictures"][0]["suggestion"] == SUGGESTION
    assert client.get(API).json()["results"] == {key: SUGGESTION}


def test_queue_previews_preserve_transparency_and_orientation_without_metadata(client):
    for kind, mode, color in [("PNG", "RGBA", (255, 0, 0, 90)), ("JPEG", "RGB", (0, 0, 255))]:
        exif = Image.Exif()
        exif[274], exif[315] = 6, "private"
        data = BytesIO()
        Image.new(mode, (400, 200), color).save(data, kind, exif=exif)
        key = upload(client, data.getvalue())
        url = f"/inbox/{key}/image"
        assert client.get(url).content == data.getvalue()
        response = client.get(url + "?thumbnail=1")
        assert response.headers["content-type"] == "image/png"
        with Image.open(BytesIO(response.content)) as thumb:
            assert thumb.size == (96, 192) and not thumb.info
            pixel = thumb.getpixel((0, 0))
            assert isinstance(pixel, tuple) and pixel[3] == (90 if kind == "PNG" else 255)
