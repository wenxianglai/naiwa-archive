"""核对随仓库提供的复训权重，安装推理环境后走完整的审核路径。"""
import json
import subprocess
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import os
import shutil
from time import monotonic, sleep

import pytest
from admin.server import create_app
from app.database import PROJECT
from app.light_models import light_python
from app.services.hybrid_search import configured_finder, HybridFinder
from scripts.search_index import demo_pictures
from fastapi.testclient import TestClient
from PIL import Image, ImageChops, ImageStat
from scripts.ask_model import light_version

from tests.stores import store

MODELS = PROJECT / "models/light"
VERSION = "light-900d018c10a06ae109ebee8052ab85f8656876ab550e605aeda229fc15248269"


def test_bundled_detector_version():
    assert light_version(MODELS) == VERSION


@pytest.fixture
def runtime():
    if not Path(light_python(MODELS)).is_relative_to(MODELS):
        pytest.skip("未安装 models/light/.venv")
    return light_python(MODELS)


def test_invalid_watermark_mask_is_not_a_clean_scan(runtime):
    subprocess.run([runtime, "-I", "-c", """
import sys
from unittest.mock import patch
import numpy as np
sys.path.insert(0, sys.argv[1])
from student_restore import Restore

with patch("student_core.net") as net:
    net.return_value.run.return_value = [np.zeros((1, 3, 64, 64)), np.full((1, 1, 64, 64), np.nan)]
    try:
        Restore().erase(np.zeros((32, 32, 3)))
    except ValueError as error:
        assert "restore_erase" in str(error)
    else:
        raise AssertionError("无效掩码不能当作干净原图")
""", MODELS / "scripts"], check=True)


def test_light_suggestions_do_not_publish_or_reject(runtime, tmp_path, monkeypatch):
    monkeypatch.setenv("NAIWA_LIGHT_MODELS", str(MODELS))
    monkeypatch.setenv("NAIWA_RESTORE_PYTHON", "")
    monkeypatch.setenv("NAIWA_TEST_POSTGRES", "0")
    root, inbox = tmp_path / "media", tmp_path / "inbox"
    inbox.mkdir()
    frog, blank = inbox / "奶蛙.png", inbox / "空白.png"
    with Image.open(PROJECT / "frontend/public/images/naiwa-04.webp") as image:
        image.thumbnail((180, 180))
        image.save(frog)
        size = image.width * 4, image.height * 4
        baseline = image.convert("RGB").resize(size, Image.Resampling.LANCZOS)
    Image.new("RGB", (128, 128), "white").save(blank)
    before = {p: p.read_bytes() for p in (blank, frog)}
    digest = sha256(before[frog]).hexdigest()
    answers = {digest: "yes", sha256(before[blank]).hexdigest(): "no"}
    with store(root) as engine, TestClient(
        create_app(root, engine=engine, inbox=inbox), base_url="http://127.0.0.1:8765",
        headers={"X-Naiwa-Admin": "1"},
    ) as client:
        deadline = monotonic() + 30
        while client.get("/inbox/scan").raise_for_status().json() != {"version": VERSION, "answers": answers}:
            assert monotonic() < deadline, "未能在后台补齐轻量识别建议"
            sleep(0.1)
        rows = client.get("/inbox").raise_for_status().json()["pictures"]
        assert {r["digest"]: r["model"]["answer"] for r in rows} == answers
        assert all(r["state"] == "waiting" for r in rows)
        path = f"/inbox/{digest}"
        report = client.post(path + "/restore").raise_for_status().json()
        assert "unclear" in report["issues"]
        assert report["residual_watermark"] is False
        assert client.get("/status").json()["waiting"] == 2
        blank_path = f"/inbox/{sha256(before[blank]).hexdigest()}"
        assert client.post(blank_path + "/accept?bulk=true", json={}).status_code == 200
        restored = report["restored"]
        png = client.get(f"/restored/{digest}/{restored}").raise_for_status().content
        assert sha256(png).hexdigest() == restored
        with Image.open(BytesIO(png)) as output:
            assert output.format == "PNG" and output.size == size
        result = client.post(path + "/accept", params={"restored": restored}, json={}).raise_for_status()
        cached = root / ".restore/light-v10" / f"{digest}.json"
        assert json.loads(cached.read_bytes())["residual_watermark"] is False
        # 以缩图前的原图作对照，确保清晰度提升来自细节恢复，而非额外噪点。
        with Image.open(PROJECT / "frontend/public/images/naiwa-04.webp") as source, Image.open(BytesIO(png)) as saved:
            reference = source.convert("RGB").resize(size, Image.Resampling.LANCZOS)
            baseline_error = ImageStat.Stat(ImageChops.difference(reference, baseline)).rms
            restored_error = ImageStat.Stat(ImageChops.difference(reference, saved.convert("RGB"))).rms
            assert sum(restored_error) < sum(baseline_error)
        assert client.get(f"/library/{result.json()['id']}/image").content == png
        assert client.get("/status").json()["waiting"] == 0
    assert {p: p.read_bytes() for p in inbox.glob("*.png")} == before
    assert not (inbox / "退回").exists()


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
    monkeypatch.setattr("admin.light_review.light_python", lambda _: python)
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
        answers = {sha256(path.read_bytes()).hexdigest(): expected for path, expected in [(blank, "no"), (frog, "yes")]}
        deadline = monotonic() + 30
        while client.get("/inbox/scan").raise_for_status().json()["answers"] != answers:
            assert monotonic() < deadline, "等待轻量审核超时"
            sleep(0.1)
        for row in client.get("/inbox?review=true").raise_for_status().json()["pictures"]:
            assert row["model"]["answer"] == answers[row["digest"]]
            assert not row.get("indexing")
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
