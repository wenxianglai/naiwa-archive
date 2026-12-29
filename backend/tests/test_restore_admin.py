import asyncio
import json
import os
import subprocess
import sys
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import IsolatedAsyncioTestCase
from unittest.mock import MagicMock, patch

from httpx import ASGITransport, AsyncClient
from PIL import Image

from admin.server import create_app
from tests.stores import store


def picture(size: int, kind: str) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (size, size), "green").save(buffer, kind)
    return buffer.getvalue()


class TestRestoreAdmin(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        self.root = tmp / "library"
        self.root.mkdir()
        self.source = tmp / "inbox" / "待审.jpg"
        self.source.parent.mkdir()
        self.original = picture(32, "JPEG")
        self.source.write_bytes(self.original)
        self.output = picture(800, "PNG")
        self.digest = sha256(self.original).hexdigest()
        self.restored = sha256(self.output).hexdigest()
        self.path = f"/inbox/{self.digest}"
        self.preview = f"/restored/{self.digest}/{self.restored}"
        self.accept = f"{self.path}/accept?restored={self.restored}"
        self.issues = ["watermark", "unclear"]
        engine = self.enterContext(store(self.root))
        app = create_app(self.root, engine=engine, inbox=self.source.parent)
        self.admin = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost", headers={"X-Naiwa-Admin": "1"}))
        for file in ("scripts/restore.py", "model/restore.pt"):
            (tmp / file).parent.mkdir()
            (tmp / file).touch()
        self.enterContext(patch.dict(os.environ, NAIWA_YOLO_MODELS=str(tmp),
                                     NAIWA_LIGHT_MODELS="", NAIWA_RESTORE_PYTHON=""))
        self.enterContext(patch("admin.restore.subprocess.run", self.run_model))

    def run_model(self, args, **options):
        source = Path(args[args.index("--source") + 1])
        assert source != self.source and source.read_bytes() == self.original
        out = Path(args[args.index("--out") + 1])
        (out / f"{self.digest}.json").write_text(json.dumps({
            "issues": self.issues, "restored": self.restored if self.issues else None}))
        if self.issues:
            (out / f"{self.digest}.png").write_bytes(self.output)

    async def entry(self):
        return (await self.admin.get("/inbox")).json()["pictures"][0]

    def use_light_models(self):
        models = self.root.parent / "轻量模型"
        for file in ("scripts/student_restore.py", "scripts/student_core.py", "scripts/restore_text.py",
                     "scripts/gallery_check.py", "model/gallery.json", "model/student/restore_erase.onnx",
                     "model/student/restore_grow2.onnx", "model/student/restore_grow4.onnx"):
            (models / file).parent.mkdir(parents=True, exist_ok=True)
            (models / file).touch()
        self.enterContext(patch("admin.restore.PROJECT", models.parent))
        self.enterContext(patch.dict(os.environ, NAIWA_LIGHT_MODELS=models.name))
        return models

    async def test_light_preview_and_bulk_review_use_separate_cache(self):
        self.issues = []
        assert (await self.admin.post(self.path + "/restore")).json()["issues"] == []
        models = self.use_light_models()
        assert "restore_issues" not in await self.entry()
        self.issues = ["unclear"]
        with patch("admin.restore.subprocess.run", side_effect=self.run_model) as launch:
            assert (await self.admin.post(self.path + "/restore")).json()["restored"] == self.restored
            command = launch.call_args.args[0]
            assert command[:2] == [sys.executable, "-I"] and "--light" in command
            assert command[command.index("--models") + 1] == str(models)
            assert (await self.admin.post(self.path + "/restore")).json()["restored"] == self.restored
            assert launch.call_count == 1
        assert (await self.admin.get(self.preview)).content == self.output
        assert (await self.entry())["restore_issues"] == self.issues
        assert (await self.admin.post(self.path + "/accept?bulk=true", json={})).status_code == 409
        with patch.dict(os.environ, NAIWA_LIGHT_MODELS=""):
            assert (await self.entry())["restore_issues"] == []
            assert (await self.admin.get(self.preview)).status_code == 409
            assert (await self.admin.post(self.accept, json={})).status_code == 409
        assert (await self.admin.post(self.accept, json={})).status_code == 200

    async def test_light_batch_uses_configured_python_and_requires_all_weights(self):
        models = self.use_light_models()
        path = "/inbox/restore-jobs"
        selection = {"digests": [self.digest]}
        with patch.dict(os.environ, NAIWA_RESTORE_PYTHON="custom-python"), patch("admin.restore.subprocess.Popen") as launch:
            launch.return_value.__enter__.return_value.stdout.readline.return_value = "keep\n"
            assert (await self.admin.post(path, json=selection)).status_code == 200
            assert (await self.wait_finished())["counts"]["keep"] == 1
            command = launch.call_args.args[0]
            assert command[:2] == ["custom-python", "-I"] and "--light" in command and "--worker" in command
            assert command[command.index("--out") + 1] == str(self.root.resolve() / ".restore/light")
        (models / "model/student/restore_grow2.onnx").unlink()
        assert (await self.admin.post(path, json=selection)).status_code == 503
        assert (await self.admin.post(self.path + "/restore")).status_code == 503

    async def test_bulk_rechecks_scan_only_report_and_allows_manual_original(self):
        assert "restore_issues" not in await self.entry()
        folder = self.root / ".restore"
        folder.mkdir()
        (folder / f"{self.digest}.json").write_bytes(b'{"issues":["unclear"]}')
        assert (await self.admin.post(self.path + "/accept?bulk=true", json={})).status_code == 409
        assert (await self.entry())["state"] == "waiting"
        assert not (await self.admin.get("/library")).json()["items"]
        result = await self.admin.post(self.path + "/accept", json={})
        assert (await self.admin.get(f"/library/{result.json()['id']}/image")).content == self.original

    async def test_bulk_waits_for_single_preview(self):
        started, release = Event(), Event()

        def pause(args, **options):
            started.set()
            assert release.wait(10)
            self.run_model(args, **options)

        with patch("admin.restore.subprocess.run", pause):
            preview = asyncio.create_task(self.admin.post(self.path + "/restore"))
            try:
                assert await asyncio.to_thread(started.wait, 5)
                assert (await self.admin.post(self.path + "/accept?bulk=true", json={})).status_code == 409
            finally:
                release.set()
                assert (await preview).status_code == 200

    async def test_bulk_allows_clean_report(self):
        self.issues = []
        assert (await self.admin.post(self.path + "/restore")).json()["issues"] == []
        assert (await self.admin.post(self.path + "/accept?bulk=true", json={})).status_code == 200

    async def test_approve_restoration_preserves_both_versions(self):
        response = await self.admin.post(self.path + "/restore")
        assert response.json() == {"issues": self.issues, "restored": self.restored}
        assert (await self.admin.get(self.preview)).content == self.output
        assert (await self.entry())["restore_issues"] == self.issues
        assert (await self.entry())["restored"] == self.restored
        assert not (await self.admin.get("/library")).json()["items"]
        result = await self.admin.post(self.accept, json={"name": "奶蛙", "tag": ["笑"]})
        item_id = result.json()["id"]
        assert (await self.admin.get(f"/library/{item_id}/image")).content == self.output
        thumbnail = await self.admin.get(f"/library/{item_id}/image?size=320")
        assert Image.open(BytesIO(thumbnail.content)).size == (320, 320)
        assert self.source.read_bytes() == self.original
        assert {file.read_bytes() for file in (self.root / "original").iterdir()} == {self.original, self.output}
        entry = await self.entry()
        assert entry["state"] == "accepted" and entry["meme"] == item_id and entry["title"] == "奶蛙"
        assert "restore_issues" not in entry
        assert "restored" not in entry
        assert (await self.admin.post(self.path + "/accept", json={})).status_code == 409
        assert (await self.admin.post(self.path + "/restore")).status_code == 409

    async def test_changed_source_or_output_never_approved(self):
        assert (await self.admin.post(self.path + "/restore")).status_code == 200
        assert (await self.admin.get(f"/restored/bad/{self.restored}")).status_code == 404
        assert (await self.admin.post(self.path + "/accept?restored=bad", json={})).status_code == 409
        self.source.write_bytes(picture(33, "JPEG"))
        assert (await self.admin.post(self.accept, json={})).status_code == 409
        self.source.write_bytes(self.original)
        (self.root / ".restore" / f"{self.digest}.png").write_bytes(picture(320, "PNG"))
        assert (await self.admin.get(self.preview)).status_code == 409
        assert (await self.admin.post(self.accept, json={})).status_code == 409
        assert not (await self.admin.get("/library")).json()["items"]

    async def test_clean_picture_and_offline_report(self):
        folder = self.root / ".restore"
        folder.mkdir()
        report = folder / f"{self.digest}.json"
        report.write_bytes(b'{"issues":["unclear"]}')
        entry = await self.entry()
        assert entry["restore_issues"] == ["unclear"] and "restored" not in entry
        report.write_text(json.dumps({"issues": ["unclear"], "restored": self.restored}))
        entry = await self.entry()
        assert entry["restore_issues"] == ["unclear"] and "restored" not in entry
        report.write_bytes(b'{"issues":["unknown"]}')
        assert "restore_issues" not in await self.entry()
        self.issues = []
        response = await self.admin.post(self.path + "/restore")
        assert response.json() == {"issues": [], "restored": None}
        entry = await self.entry()
        assert entry["restore_issues"] == [] and "restored" not in entry
        assert (await self.admin.post(self.accept, json={})).status_code == 409
        assert (await self.admin.put(self.path, json={"reason": "不合适"})).status_code == 200
        assert (await self.admin.post(self.path + "/restore")).status_code == 409

    async def test_library_preview_checks_current_version(self):
        item_id = (await self.admin.post(self.path + "/accept", json={})).json()["id"]
        path = f"/library/{item_id}"
        assert (await self.admin.post(f"{path}/restore?digest={self.restored}")).status_code == 409
        response = await self.admin.post(f"{path}/restore?digest={self.digest}")
        assert response.json() == {"issues": self.issues, "restored": self.restored}
        assert (await self.admin.get(f"{path}/image")).content == self.original
        assert (await self.admin.get(self.preview)).content == self.output

    async def test_model_failure_leaves_original_available(self):
        with patch.dict(os.environ, NAIWA_YOLO_MODELS=str(self.root / "missing")):
            assert (await self.admin.post(self.path + "/restore")).status_code == 503
        with patch("admin.restore.subprocess.run", side_effect=subprocess.TimeoutExpired("model", 1)):
            assert (await self.admin.post(self.path + "/restore")).status_code == 504
        assert (await self.admin.post(self.path + "/accept", json={})).status_code == 200

    async def test_incomplete_publish_rolls_back(self):
        assert (await self.admin.post(self.path + "/restore")).status_code == 200
        (self.root / "640").touch()
        assert (await self.admin.post(self.accept, json={})).status_code == 422
        assert (await self.entry())["state"] == "waiting"
        assert not (await self.admin.get("/library")).json()["items"]
        assert not list((self.root / "original").iterdir())
        assert self.source.read_bytes() == self.original

    async def wait_finished(self):
        for _ in range(200):
            job = (await self.admin.get("/inbox/restore-jobs")).json()
            if job["state"] not in ("running", "stopping"):
                return job
            await asyncio.sleep(0.01)
        raise AssertionError("任务未结束")

    async def test_batch_refuses_missing_model_and_recovers_after_start_failure(self):
        path = "/inbox/restore-jobs"
        selection = {"digests": [self.digest]}
        with patch.dict(os.environ, NAIWA_YOLO_MODELS=str(self.root / "missing")):
            assert (await self.admin.post(path, json=selection)).status_code == 503
        with patch("admin.restore.subprocess.Popen", side_effect=FileNotFoundError):
            assert (await self.admin.post(path, json=selection)).status_code == 200
            failed = await self.wait_finished()
            assert failed["state"] == "failed" and failed["error"]
        assert (await self.admin.post(self.path + "/restore")).status_code == 200
        assert (await self.admin.post(self.accept, json={})).status_code == 200
        assert (await self.admin.post(path, json=selection)).status_code == 409

    async def test_batch_stop_keeps_completed_work_and_releases_queue(self):
        path = "/inbox/restore-jobs"
        assert (await self.admin.get(path)).json()["state"] == "idle"
        other = picture(45, "JPEG")
        (self.source.parent / "第二张.jpg").write_bytes(other)
        selection = {"digests": [self.digest, sha256(other).hexdigest(), self.digest, "missing"]}
        started, release = Event(), Event()

        def first():
            started.set()
            assert release.wait(10)
            return "both\n"

        worker = MagicMock()
        worker.stdout.readline.side_effect = first
        with patch("admin.restore.subprocess.Popen") as launch:
            launch.return_value.__enter__.return_value = worker
            job = (await self.admin.post(path, json=selection)).json()
            assert job["total"] == 2 and job["state"] == "running"
            try:
                assert await asyncio.to_thread(started.wait, 5)
                assert (await self.admin.get(path)).json()["current"]
                assert (await self.admin.post(path, json=selection)).status_code == 409
                assert (await self.admin.post(f"{path}/stale/stop")).status_code == 409
                assert (await self.admin.post(f"{path}/{job['id']}/stop")).json()["state"] == "stopping"
            finally:
                release.set()
            stopped = await self.wait_finished()
            assert stopped["state"] == "stopped" and stopped["completed"] == 1
            assert stopped["counts"] == {"keep": 0, "erase": 0, "enhance": 0, "both": 1}
            worker.stdout.readline.side_effect = ["failed\n", "erase\n"]
            assert (await self.admin.post(path, json=selection)).status_code == 200
            done = await self.wait_finished()
            assert done["state"] == "done" and done["completed"] == 2 and done["failed"] == 1
            assert done["counts"]["erase"] == 1 and done["current"] is None
        assert not (await self.admin.get("/library")).json()["items"]

    async def test_batch_reports_real_stage_progress_and_last_outcome(self):
        path = "/inbox/restore-jobs"
        selection = {"digests": [self.digest]}
        gates = {step: Event() for step in ("detecting", "enhancing", "saving", "done")}
        entered = {step: Event() for step in ("detecting", "enhancing", "saving")}

        def stream():
            for step in ("detecting", "enhancing", "saving"):
                entered[step].set()
                assert gates[step].wait(5)
                yield f"stage:{step}\n"
            assert gates["done"].wait(5)
            yield "both\n"

        lines = stream()
        worker = MagicMock()
        worker.stdout.readline.side_effect = lambda: next(lines)
        with patch("admin.restore.subprocess.Popen") as launch:
            launch.return_value.__enter__.return_value = worker
            started = (await self.admin.post(path, json=selection)).json()
            assert started["total"] == 1 and started["state"] == "running"
            try:
                assert await asyncio.to_thread(entered["detecting"].wait, 5)
                # Before the first stage line arrives, job reports loading.
                initial = (await self.admin.get(path)).json()
                assert initial["stage"] == "loading" and initial["stage_progress"] == 0.08
                gates["detecting"].set()

                assert await asyncio.to_thread(entered["enhancing"].wait, 5)
                detecting = (await self.admin.get(path)).json()
                assert detecting["stage"] == "detecting" and detecting["stage_progress"] == 0.28
                gates["enhancing"].set()

                assert await asyncio.to_thread(entered["saving"].wait, 5)
                enhancing = (await self.admin.get(path)).json()
                assert enhancing["stage"] == "enhancing" and enhancing["stage_progress"] == 0.68
                gates["saving"].set()

                # Wait briefly for saving stage to be read by worker thread.
                for _ in range(100):
                    saving = (await self.admin.get(path)).json()
                    if saving["stage"] == "saving":
                        break
                    await asyncio.sleep(0.01)
                assert saving["stage"] == "saving" and saving["stage_progress"] == 0.9
                gates["done"].set()
            finally:
                for gate in gates.values():
                    gate.set()
            done = await self.wait_finished()
            assert done["state"] == "done" and done["completed"] == 1
            assert done["stage"] is None and done["stage_progress"] == 0.0
            assert done["counts"] == {"keep": 0, "erase": 0, "enhance": 0, "both": 1}
            assert done["last"] == {"name": "待审.jpg", "scene": "both"}

    async def test_cached_output_must_match_report(self):
        folder = self.root / ".restore"
        folder.mkdir()
        png = folder / f"{self.digest}.png"
        png.write_bytes(self.output)
        report = folder / f"{self.digest}.json"
        report.write_text(json.dumps({"issues": self.issues, "restored": self.restored}))
        with patch.dict(os.environ, NAIWA_YOLO_MODELS=str(self.root / "missing")):
            assert (await self.admin.post(self.path + "/restore")).json()["restored"] == self.restored
            png.write_bytes(self.original)
            assert (await self.admin.post(self.path + "/restore")).status_code == 503
            assert (await self.admin.get(self.preview)).status_code == 409
