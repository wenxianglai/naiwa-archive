"""核对随仓库提供的复训权重，安装推理环境后走完整的审核路径。"""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
from time import monotonic, sleep

from fastapi.testclient import TestClient
from PIL import Image, ImageChops, ImageStat
import pytest

from admin.server import create_app
from app.database import PROJECT
from app.light_models import light_python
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
        for bulk in (False, True):
            assert client.post(path + "/accept", params={"bulk": bulk}, json={}).status_code == 409
        report = client.post(path + "/restore").raise_for_status().json()
        assert "unclear" in report["issues"]
        assert client.get("/status").json()["waiting"] == 2
        assert client.post(path + "/accept?bulk=true", json={}).status_code == 409
        restored = report["restored"]
        png = client.get(f"/restored/{digest}/{restored}").raise_for_status().content
        assert sha256(png).hexdigest() == restored
        with Image.open(BytesIO(png)) as output:
            assert output.format == "PNG" and output.size == size
        result = client.post(path + "/accept", params={"restored": restored}, json={}).raise_for_status()
        final_report = root / ".restore/light-v7" / f"{restored}.json"
        assert json.loads(final_report.read_bytes())["issues"] == []
        # 以缩图前的原图作对照，确保清晰度提升来自细节恢复，而非额外噪点。
        with Image.open(PROJECT / "frontend/public/images/naiwa-04.webp") as source, Image.open(BytesIO(png)) as saved:
            reference = source.convert("RGB").resize(size, Image.Resampling.LANCZOS)
            baseline_error = ImageStat.Stat(ImageChops.difference(reference, baseline)).rms
            restored_error = ImageStat.Stat(ImageChops.difference(reference, saved.convert("RGB"))).rms
            assert sum(restored_error) < sum(baseline_error)
        assert client.get(f"/library/{result.json()['id']}/image").content == png
        assert client.get("/status").json()["waiting"] == 1
    assert {p: p.read_bytes() for p in inbox.glob("*.png")} == before
    assert not (inbox / "退回").exists()
