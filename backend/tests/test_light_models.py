"""指定 NAIWA_TEST_LIGHT_MODELS 后，用真实 ONNX 权重和临时图库验证三条推理路径。"""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
from time import monotonic, sleep

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from admin.server import create_app
from app.database import PROJECT
from app.light_models import light_python
from app.services.hybrid_search import configured_finder, HybridFinder
from scripts.search_index import demo_pictures
from tests.stores import store


@pytest.fixture
def light(tmp_path, monkeypatch):
    directory = os.getenv("NAIWA_TEST_LIGHT_MODELS")
    if not directory:
        pytest.skip("未指定轻量模型仓库")
    source = (PROJECT / directory).resolve()
    models = tmp_path / "models"
    for name in ("student_core", "student_detect", "student_restore", "student_search",
                 "gallery_check", "restore_text", "suggest"):
        path = Path("scripts") / f"{name}.py"
        (models / path.parent).mkdir(exist_ok=True, parents=True)
        shutil.copyfile(source / path, models / path)
    shutil.copytree(source / "model/student", models / "model/student")
    shutil.copyfile(source / "model/gallery.json", models / "model/gallery.json")
    (models / "data").mkdir()
    for name in ("search_typed.json", "search_pinyin.json"):
        shutil.copyfile(source / "data" / name, models / "data" / name)
    monkeypatch.setenv("NAIWA_LIGHT_MODELS", str(models))
    monkeypatch.setenv("NAIWA_SEARCH_URL", "")
    monkeypatch.setenv("NAIWA_TEST_POSTGRES", "0")
    python = light_python(source)
    for task in ("SEARCH", "REVIEW", "RESTORE"):
        monkeypatch.setenv(f"NAIWA_{task}_PYTHON", python)
    return python, models


def test_review_and_restore_light(light, tmp_path):
    root, inbox = tmp_path / "media", tmp_path / "inbox"
    inbox.mkdir()
    frog, blank = inbox / "奶蛙.png", inbox / "空白.png"
    with Image.open(PROJECT / "frontend/public/images/naiwa-04.webp") as image:
        image.thumbnail((180, 180))
        image.save(frog)
        size = image.width * 4, image.height * 4
    Image.new("RGB", (128, 128), "white").save(blank)
    with store(root) as engine, TestClient(
        create_app(root, engine=engine, inbox=inbox), base_url="http://127.0.0.1:8765",
        headers={"X-Naiwa-Admin": "1"},
    ) as client:
        for path, expected in [(blank, "no"), (frog, "yes")]:
            digest = sha256(path.read_bytes()).hexdigest()
            deadline = monotonic() + 30
            while True:
                result = client.post(f"/inbox/{digest}/analyze").raise_for_status().json()
                if result["status"] != "pending":
                    break
                assert monotonic() < deadline, "等待轻量审核超时"
                sleep(0.1)
            assert result["status"] == "ready" and result["model"]["answer"] == expected
            assert not result["indexing"]
        digest = sha256(frog.read_bytes()).hexdigest()
        report = client.post(f"/inbox/{digest}/restore").raise_for_status().json()
        assert "unclear" in report["issues"]
        png = client.get(f"/restored/{digest}/{report['restored']}").raise_for_status().content
        assert sha256(png).hexdigest() == report["restored"]
        with Image.open(BytesIO(png)) as output:
            assert output.format == "PNG" and output.size == size
            low, high = output.convert("L").getextrema()
            assert low != high
        assert sha256(frog.read_bytes()).hexdigest() == digest
        assert [p["state"] for p in client.get("/inbox").json()["pictures"]] == ["waiting", "waiting"]


def test_light_restore_large_blurry_picture(light, tmp_path):
    from PIL import ImageDraw
    from admin.restore import preview, read_preview

    image = Image.new("RGB", (2048, 512), "white")
    ImageDraw.Draw(image).ellipse((50, 80, 1500, 430), fill="lightblue")
    buffer = BytesIO()
    image.save(buffer, "PNG")
    raw = buffer.getvalue()
    result = preview(tmp_path, raw)
    assert result.restored and "unclear" in result.issues
    png = read_preview(tmp_path, sha256(raw).hexdigest(), result.restored)
    with Image.open(BytesIO(png)) as output:
        assert output.size == image.size and output.tobytes() != image.tobytes()


def test_light_search_outside_suggestions(light):
    python, models = light
    subprocess.run([python, "-E", "-X", "utf8", str(PROJECT / "backend/scripts/search_index.py"),
                    "--light", "--models", str(models), "--compile"], check=True)
    finder = configured_finder(demo=True)
    assert isinstance(finder, HybridFinder)
    try:
        assert finder.suggest("haol")[0][0] == "好累"
        pictures = demo_pictures()
        for query, number in [("我要累死了", 17), ("奶蛙在伦敦的雨夜里", 5)]:
            assert finder.clean(query) not in finder.known
            assert finder(query)[0] == pictures[f"naiwa-{number:02d}.webp"]["sha256"]
    finally:
        finder.model.close()
