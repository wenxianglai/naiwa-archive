"""轻量模型在独立进程中给出建议，审核数据只放在临时目录。"""
from hashlib import sha256
import json
import sys
from time import monotonic, sleep
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from admin.light_review import LightReview
from admin.opinions import ANSWERS, LIGHT_ANSWERS
from admin.server import create_app
from app.services.ingest import Metadata, ingest
from scripts import ask_model
from tests.stores import store


def photo(path, color):
    Image.new("RGB", (32, 24), color).save(path)
    return sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def job(tmp_path, monkeypatch):
    inbox, root, models = tmp_path / "inbox", tmp_path / "library", tmp_path / "light"
    inbox.mkdir()
    student = models / "model/student"
    student.mkdir(parents=True)
    (student / "detect.onnx").write_bytes(b"weights")
    (student / "detect.json").write_bytes(b"{}")
    (models / "scripts").mkdir()
    (models / "scripts/student_detect.py").write_text("""
class Checker:
    def check(self, path):
        if path.stem == "bad":
            raise ValueError
        return {"answer": {"red": "yes", "green": "unsure"}.get(path.stem, "no"), "score": 0.5}
""", encoding="utf8")
    monkeypatch.setenv("NAIWA_LIGHT_MODELS", str(models))
    with store(root) as engine:
        yield LightReview(root, inbox, models, engine)


def test_cloud_never_starts_configured_light_model(job):
    with patch("admin.server.LightReview.start", side_effect=AssertionError("unexpected cloud inference")):
        app = create_app(job.root, engine=job.engine, inbox=job.inbox, cloud=True)
        with TestClient(app, base_url="http://127.0.0.1") as client:
            assert not client.get("/inbox").json().get("light")
            assert not client.get("/inbox/scan").json()["answers"]


def test_background_scan_only_advises_on_pending_files(job):
    inbox = job.inbox
    rejected = inbox / "退回/不是奶蛙"
    rejected.mkdir(parents=True)
    photo(rejected / "earlier.png", "purple")
    Image.linear_gradient("L").transpose(Image.Transpose.ROTATE_270).save(inbox / "accepted.png")
    ingest((inbox / "accepted.png").read_bytes(), Metadata(), job.root, job.engine)
    red = photo(inbox / "red.png", "red")
    green = photo(inbox / "green.png", "green")
    blue = photo(inbox / "蓝色.png", "blue")
    photo(inbox / "蓝色副本.png", "blue")
    draft = inbox / f".drafts/{blue}.json"
    draft.parent.mkdir()
    draft.write_bytes(b'{"name":"original"}')
    (inbox / ANSWERS).write_text(json.dumps(dict(digest=red, answer="no")) + "\n"
                                 + json.dumps(dict(digest=blue, answer="yes", copy_of=red)))
    before = {p: p.read_bytes() for p in inbox.rglob("*") if p.is_file()}
    app = create_app(job.root, engine=job.engine, inbox=inbox)
    with TestClient(app, base_url="http://127.0.0.1:8765", headers={"X-Naiwa-Admin": "1"}) as client:
        until = monotonic() + 10
        while len((scan := client.get("/inbox/scan").json())["answers"]) < 3 and monotonic() < until:
            sleep(.05)
        assert scan == {"version": ask_model.light_version(job.models),
                        "answers": {red: "yes", green: "unsure", blue: "no"}}
        listing = client.get("/inbox").json()
        assert listing["light"] is True
        pictures = {p["digest"]: p for p in listing["pictures"]}
        assert {key for key, p in pictures.items() if p["state"] == "waiting"} == {red, green, blue}
        assert pictures[blue]["model"] == {"answer": "no", "tag": [], "series": None}
        assert pictures[blue]["twin"] == red
        assert pictures[blue]["draft"] == {"name": "original"}
        assert len(client.get("/library").json()["items"]) == 1
        assert client.post(f"/inbox/{blue}/accept", json={"name": "人工通过"}).status_code == 200
        published = client.get("/library").json()["items"]
        assert len(published) == 2 and published[0]["name"] == "人工通过"
    assert all(p.read_bytes() == raw for p, raw in before.items())
    assert len([line for line in (inbox / LIGHT_ANSWERS).read_bytes().splitlines() if line]) == 3


def test_cli_resumes_light_cache_and_rescans_on_change(job, monkeypatch):
    digest = photo(job.inbox / "blue.png", "blue")
    cache = job.inbox / LIGHT_ANSWERS
    version = ask_model.light_version(job.models)
    cache.write_bytes(json.dumps(dict(digest=digest, answer="yes", review_version="old")).encode() + b'\n{"')
    monkeypatch.setattr(sys, "argv", ["ask_model.py", "--light", "--inbox", str(job.inbox),
                                    "--library", str(job.root)])
    assert ask_model.main() == 0
    saved = cache.read_bytes()
    assert json.loads(saved.splitlines()[-1])["review_version"] == version
    assert ask_model.main() == 0
    assert cache.read_bytes() == saved
    config = job.models / "model/student/detect.json"
    config.write_bytes(b'{"change":1}')
    app = create_app(job.root, engine=job.engine, inbox=job.inbox)
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    try:
        assert client.get("/inbox/scan").json()["answers"] == {}
        assert client.get("/inbox").json()["pictures"][0]["model"] is None
        assert ask_model.main() == 0
        assert client.get("/inbox/scan").json()["answers"] == {digest: "no"}
        config.unlink()
        assert client.get("/inbox/scan").json() == {"version": None, "answers": {}, "unavailable": True}
        assert client.get("/inbox").json()["pictures"][0]["state"] == "waiting"
    finally:
        client.close()


@pytest.mark.parametrize("change", ["replace", "accept", "revise", "stop"])
def test_changes_during_inference_discard_result(job, monkeypatch, change):
    photo(job.inbox / "red.png", "red")
    ask = job._ask

    def changed(child, entry):
        row = ask(child, entry)
        assert row and row.answer == "yes"
        if change == "replace":
            photo(entry.path, "green")
        elif change == "accept":
            ingest(entry.path.read_bytes(), Metadata(), job.root, job.engine)
        elif change == "revise":
            (job.models / "model/student/detect.onnx").write_bytes(b"new weights")
        else:
            job.close()
        return row

    monkeypatch.setattr(job, "_ask", changed)
    job.scan_once()
    assert not (job.inbox / LIGHT_ANSWERS).exists()


def test_bad_image_does_not_block_other_suggestions(job):
    photo(job.inbox / "bad.png", "red")
    digest = photo(job.inbox / "green.png", "green")
    assert job.scan_once() == 1
    row = json.loads((job.inbox / LIGHT_ANSWERS).read_bytes())
    assert row["digest"] == digest and row["answer"] == "unsure"
