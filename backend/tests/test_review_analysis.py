"""逐张审核只写建议，测试使用隔离图库，不下载权重。"""
from hashlib import sha256
from io import BytesIO
import json
from threading import Event
from time import monotonic, sleep
from unittest.mock import Mock

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from admin.analysis import Analyzer
from admin.light_review import LightReview
from admin.opinions import ANSWERS, LIGHT_ANSWERS, add_opinions
from admin.server import create_app
from scripts.ask_model import MODELS
from tests.stores import store


def photo(path, color):
    data = BytesIO()
    Image.new("RGB", (32, 24), color).save(data, "PNG")
    path.write_bytes(data.getvalue())
    return sha256(data.getvalue()).hexdigest()


@pytest.fixture()
def review(tmp_path, monkeypatch):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    models = tmp_path / "models"
    (models / "model").mkdir(parents=True)
    for name in MODELS:
        (models / "model" / name).write_bytes(b"test")
    monkeypatch.setenv("NAIWA_YOLO_MODELS", str(models))
    root = tmp_path / "library"
    with store(root) as engine:
        app = create_app(root, engine=engine, inbox=inbox)
        with TestClient(app, base_url="http://127.0.0.1:8765", headers={"X-Naiwa-Admin": "1"}) as client:
            yield client, inbox


def test_review_names_only_use_verified_source_titles(review):
    client, inbox = review
    a = photo(inbox / "0001.png", "red")
    b = photo(inbox / "另一张.png", "blue")
    folder = inbox / ".sources"
    folder.mkdir()
    record = json.dumps({"sha256": a, "title": "  奶蛙伸手打招呼  ", "url": "private"})
    for digest in (a, b):
        (folder / f"{digest}.json").write_text(record, encoding="utf8")
    pictures = {p["digest"]: p for p in client.get("/inbox").json()["pictures"]}
    assert pictures[a]["source_title"] == "奶蛙伸手打招呼"
    assert pictures[a]["name"] == "0001.png" and "url" not in pictures[a]
    assert "source_title" not in pictures[b]
    assert client.put(f"/inbox/{a}", json={"reason": "重复了"}).json()["source_title"] == "奶蛙伸手打招呼"
    (folder / f"{a}.json").write_text("{", encoding="utf8")
    assert all("source_title" not in p for p in client.get("/inbox").json()["pictures"])


def answer(digest, copy=None):
    model = dict(answer="no", tag=["奶蛙", "变身"], series="形态变体")
    row = dict(digest=digest, model="version", **model, copy_of=copy)
    return dict(status="ready", model=model, row=row, indexing=False)


def wait(client, digest):
    deadline = monotonic() + 5
    while monotonic() < deadline:
        response = client.post(f"/inbox/{digest}/analyze")
        assert response.status_code == 200, response.text
        if response.json()["status"] != "pending":
            return response.json()
        sleep(0.02)
    pytest.fail("等待后台推理超时")


def test_automatic_opinion_is_advisory_and_idempotent(review, monkeypatch):
    client, inbox = review
    a = photo(inbox / "a.png", "red")
    b = photo(inbox / "b.png", "blue")
    calls = []
    release = Event()

    def ask(self, digest, path):
        calls.append(digest)
        assert path == inbox / "a.png"
        assert release.wait(3)
        return answer(digest, b)

    monkeypatch.setattr(Analyzer, "_ask", ask)
    url = f"/inbox/{a}/analyze"
    try:
        assert client.post(url, headers={"X-Naiwa-Admin": ""}).status_code == 403
        assert client.post(url).json()["status"] == "pending"
        assert client.post(url).json()["status"] == "pending"
        assert client.get("/inbox").status_code == 200
    finally:
        release.set()
    result = wait(client, a)
    assert result == dict(status="ready", model=answer(a)["model"], similar=None, twin=b, indexing=False)
    assert wait(client, a) == result and calls == [a]
    rows = (inbox / ".model.jsonl").read_text("utf8").strip().splitlines()
    assert len(rows) == 1 and json.loads(rows[0])["digest"] == a
    pictures = client.get("/inbox").json()["pictures"]
    assert [e["state"] for e in pictures] == ["waiting", "waiting"]
    assert pictures[0]["model"] == result["model"]
    assert not client.get("/library").json()["items"]
    assert client.put(f"/inbox/{b}", json={"reason": "重复了"}).status_code == 200
    assert wait(client, a)["twin"] is None
    assert client.post(f"/inbox/{b}/analyze").status_code == 409


def test_incomplete_index_blocks_bulk_accept_until_complete(review, monkeypatch):
    client, inbox = review
    digest = photo(inbox / "a.png", "red")
    url = f"/inbox/{digest}"
    result = answer(digest)
    result["model"]["answer"] = result["row"]["answer"] = "yes"
    monkeypatch.setattr(Analyzer, "request", lambda *_: result)

    for indexing in (True, False):
        result["indexing"] = result["row"]["indexing"] = indexing
        assert client.post(url + "/analyze").json()["indexing"] is indexing
        entry = client.get("/inbox").json()["pictures"][0]
        assert entry["model"]["answer"] == "yes" and not entry["similar"] and not entry["twin"]
        response = client.post(url + "/accept?bulk=true", json={})
        assert response.status_code == (409 if indexing else 200)
        assert entry["indexing"] is indexing
        if indexing:
            assert not client.get("/library").json()["items"]


@pytest.mark.parametrize("query", ["", "?bulk=true&expected_indexing=true"])
def test_pending_index_allows_explicit_manual_review(review, query):
    client, inbox = review
    digest = photo(inbox / "a.png", "red")
    row = dict(digest=digest, answer="yes", indexing=True)
    (inbox / ".model.jsonl").write_text(json.dumps(row), "utf8")
    assert client.post(f"/inbox/{digest}/accept{query}", json={}).status_code == 200


def test_stale_result_cannot_modify_replacement(review, monkeypatch):
    client, inbox = review
    path = inbox / "a.png"
    digest = photo(path, "red")

    def replace(self, key, file):
        photo(file, "blue")
        return answer(key)

    monkeypatch.setattr(Analyzer, "request", replace)
    assert client.post(f"/inbox/{digest}/analyze").status_code == 409
    assert not (inbox / ".model.jsonl").exists()
    assert client.post("/inbox/invalid/analyze").status_code == 404


def test_light_review_only_detects_and_reloads_changes(tmp_path, monkeypatch):
    folder = tmp_path / "light"
    monkeypatch.setenv("NAIWA_LIGHT_MODELS", str(folder))
    monkeypatch.setattr(LightReview, "start", lambda self: None)
    scripts = folder / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "student_detect.py").write_text("""
from pathlib import Path

class Checker:
    def __init__(self):
        folder = Path(__file__).parents[1] / "model/student"
        self.answer = (folder / "detect.onnx").read_text()
        self.score = float((folder / "detect.json").read_text())

    def check(self, path):
        return dict(answer=self.answer, score=self.score, boxes=[], frame=0, note="")
""", encoding="utf8")
    student = folder / "model/student"
    student.mkdir(parents=True)
    (student / "detect.json").write_text("0.01")
    (student / "detect.onnx").write_text("no")
    root, inbox = tmp_path / "library", tmp_path / "inbox"
    inbox.mkdir()
    digest = photo(inbox / "待审.png", "red")
    old = json.dumps(dict(digest=digest, answer="yes", tag=["变身"])).encode()
    (inbox / ANSWERS).write_bytes(old)
    with store(root) as engine:
        (root / "crawl").mkdir(parents=True)
        (root / "crawl/review.json").write_bytes(b"invalid")
        scan = LightReview(root, inbox, folder, engine)
        app = create_app(root, engine=engine, inbox=inbox)
        with TestClient(app, base_url="http://127.0.0.1:8765", headers={"X-Naiwa-Admin": "1"}) as client:
            def picture():
                return client.get("/inbox").json()["pictures"][0]

            assert picture()["model"] is None
            assert scan._poll()
            assert client.get("/inbox/scan").json()["answers"] == {digest: "no"}
            assert picture()["model"] == dict(answer="no", tag=[], series=None)
            assert picture()["state"] == "waiting"
            cache = inbox / LIGHT_ANSWERS
            assert json.loads(cache.read_bytes())["score"] == 0.01
            (student / "detect.onnx").write_text("yes")
            assert picture()["model"] is None
            assert scan._poll()
            assert picture()["model"]["answer"] == "yes"
            (student / "detect.json").write_text("0.85")
            assert picture()["model"] is None
            assert scan._poll()
            assert json.loads(cache.read_bytes().splitlines()[-1])["score"] == 0.85
            (student / "detect.onnx").unlink()
            assert picture()["model"] is None
            assert client.get("/inbox/scan").json()["unavailable"]
    assert (inbox / ANSWERS).read_bytes() == old
    assert not (inbox / ".similar.db").exists()
    views = [dict(state="waiting", digest=digest, similar=None)]
    add_opinions(views, inbox, {})
    assert views[0]["model"] == dict(answer="yes", tag=["变身"], series=None)


def test_failing_worker_preserves_manual_review(review, monkeypatch):
    client, inbox = review
    digest = photo(inbox / "a.png", "green")

    def missing(self):
        raise FileNotFoundError("local-env-path")

    monkeypatch.setattr(Analyzer, "_start", missing)
    result = wait(client, digest)
    assert result["status"] == "unavailable" and "local-env-path" not in result["message"]
    assert client.get("/inbox").json()["pictures"][0]["state"] == "waiting"
    assert not (inbox / ".model.jsonl").exists()


def test_out_of_order_model_matches_and_cycle(tmp_path):
    a, b, c = (key * 64 for key in "abc")
    rows = [dict(digest=key, copy_of=other, answer="yes") for key, other in [(b, a), (c, b), (a, b)]]
    (tmp_path / ".model.jsonl").write_text("\n".join(map(json.dumps, rows)), "utf8")
    views = [dict(state="waiting", digest=k, similar=None) for k in (a, b, c)]
    add_opinions(views, tmp_path, {})
    assert [v["twin"] for v in views] == [None, a, a]
    add_opinions(views, tmp_path, {c: 29})
    assert [v["similar"] for v in views] == [29, 29, 29]


@pytest.mark.parametrize("initial,score,expected", [
    ("yes", 0.2, "unsure"), ("no", 0.9, "unsure"), ("yes", 0.6, "yes"), ("unsure", 0.7, "unsure"),
])
def test_crawler_disagreement_requires_review(tmp_path, monkeypatch, initial, score, expected):
    analyzer = Analyzer(tmp_path, tmp_path)
    image = tmp_path / "photo.png"
    photo(image, "blue")
    row = dict(answer=initial)
    analyzer._cross_check(row, image)
    assert row == dict(answer=initial)
    (tmp_path / "crawl").mkdir()
    (tmp_path / "crawl/naiwa-vision.json").touch()
    classifier = Mock(return_value=score, threshold=0.5)
    monkeypatch.setattr("admin.analysis.load_filter", lambda model: classifier)
    analyzer._cross_check(row, image)
    assert row["answer"] == expected
    assert row["vision_score"] == score
    assert row.get("review_answer", initial) == initial
