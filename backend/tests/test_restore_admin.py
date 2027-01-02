import asyncio
import json
import os
import subprocess
import sys
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Timer
from unittest import IsolatedAsyncioTestCase
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy.orm import Session

from admin.server import create_app
from admin import restore
from app.models import ArchiveItem, RestoreSource, SimilarMeme
from app.services.ingest import Metadata, ingest, prepare
from scripts.backup import backup, inventory
from scripts.restore_images import process
from tests.stores import record_scan, store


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
        self.original = picture(64, "JPEG")
        self.source.write_bytes(self.original)
        self.output = picture(800, "PNG")
        self.digest = sha256(self.original).hexdigest()
        self.restored = sha256(self.output).hexdigest()
        self.path = f"/inbox/{self.digest}"
        self.scenes = self.root / ".restore" / "scenes.json"
        self.preview = f"/restored/{self.digest}/{self.restored}"
        self.accept = f"{self.path}/accept?restored={self.restored}"
        self.issues = ["watermark", "unclear"]
        self.engine = self.enterContext(store(self.root))
        app = create_app(self.root, engine=self.engine, inbox=self.source.parent)
        self.admin = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost", headers={"X-Naiwa-Admin": "1"}))
        for file in ("scripts/restore.py", "model/restore.pt"):
            (tmp / file).parent.mkdir()
            (tmp / file).touch()
        self.enterContext(patch.dict(os.environ, NAIWA_YOLO_MODELS=str(tmp), NAIWA_RESTORE_PYTHON=""))
        self.enterContext(patch("admin.restore._run_preview", self.run_model))

    def run_model(self, args, env):
        source = Path(args[args.index("--source") + 1])
        assert "--scan-only" not in args
        assert source != self.source and source.read_bytes() == self.original
        out = Path(args[args.index("--out") + 1])
        report = {"version": restore.REPORT_VERSION, "issues": self.issues,
                  "restored": self.restored if self.issues else None}
        if "--light" in args and self.issues:
            report["residual_watermark"] = True
        if self.scenes.exists():
            assert Path(args[args.index("--review-dir") + 1]).samefile(self.scenes.parent)
            report["review"] = json.loads(self.scenes.read_bytes())[self.digest]
        (out / f"{self.digest}.json").write_text(json.dumps(report))
        if self.issues:
            (out / f"{self.digest}.png").write_bytes(self.output)

    async def entry(self):
        return (await self.admin.get("/inbox")).json()["pictures"][0]

    async def test_manual_bulk_approval_can_keep_flagged_original(self):
        assert "restore_issues" not in await self.entry()
        self.scenes.parent.mkdir()
        self.scenes.with_name(f"{self.digest}.json").write_text(json.dumps({
            "version": restore.REPORT_VERSION, "issues": self.issues}))
        assert (await self.entry())["restore_issues"] == self.issues
        assert (await self.entry())["state"] == "waiting"
        assert not (await self.admin.get("/library")).json()["items"]
        result = await self.admin.post(self.path + "/accept?bulk=true", json={})
        assert (await self.admin.get(f"/library/{result.json()['id']}/image")).content == self.original

    async def test_bulk_can_keep_original_during_single_preview(self):
        started, release = Event(), Event()

        def pause(args, env):
            started.set()
            assert release.wait(10)
            self.run_model(args, env)

        with patch("admin.restore._run_preview", pause):
            preview = asyncio.create_task(self.admin.post(self.path + "/restore"))
            try:
                assert await asyncio.to_thread(started.wait, 5)
                result = await self.admin.post(self.path + "/accept?bulk=true", json={})
                assert result.status_code == 200
            finally:
                release.set()
                assert (await preview).status_code == 200
        assert (await self.admin.get(f"/library/{result.json()['id']}/image")).content == self.original
        assert (await self.admin.post(self.accept, json={})).status_code == 409

    async def test_bulk_allows_clean_report(self):
        self.issues = []
        assert (await self.admin.post(self.path + "/restore")).json()["issues"] == []
        assert (await self.admin.post(self.path + "/accept?bulk=true", json={})).status_code == 200

    async def test_approve_restoration_preserves_both_versions(self):
        response = await self.admin.post(self.path + "/restore")
        assert response.json() == {"issues": self.issues, "restored": self.restored}
        assert (await self.admin.get(self.preview)).content == self.output
        assert (await self.entry())["restore_issues"] == self.issues
        assert (await self.admin.post(self.accept + "&bulk=true", json={})).status_code == 409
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
        assert (await self.admin.post(self.path + "/accept", json={})).status_code == 409
        assert (await self.admin.post(self.path + "/restore")).status_code == 409

    def use_light_models(self):
        models = self.root.parent / "轻量模型"
        for file in ("scripts/student_restore.py", "scripts/student_core.py", "model/student/restore_erase.onnx",
                     "model/student/restore_grow2.onnx", "model/student/restore_grow4.onnx"):
            (models / file).parent.mkdir(parents=True, exist_ok=True)
            (models / file).touch()
        self.enterContext(patch.dict(os.environ, NAIWA_LIGHT_MODELS=str(models),
                                     NAIWA_YOLO_MODELS=str(self.root / "missing")))
        return models

    async def test_light_preview_ignores_legacy_reports_and_checks_shared_review(self):
        record_scan(self.root, self.digest)
        record_scan(self.root, self.restored)
        models = self.use_light_models()
        assert "restore_issues" not in await self.entry()
        folder = self.scenes.parent / "light"
        folder.mkdir()
        (folder / f"{self.digest}.json").write_bytes(b'{"issues":[]}')
        assert "restore_issues" not in await self.entry()
        previous = self.scenes.parent / "light-v7"
        previous.mkdir()
        (previous / f"{self.digest}.json").write_text(json.dumps({
            "version": restore.REPORT_VERSION, "issues": self.issues, "restored": self.restored,
        }))
        (previous / f"{self.digest}.png").write_bytes(self.output)
        assert (await self.admin.get(self.preview)).status_code == 409
        with patch("admin.restore._run_preview", side_effect=self.run_model) as launch:
            result = (await self.admin.post(self.path + "/restore")).json()
            assert result["restored"] == self.restored
            assert result["residual_watermark"] is True
            assert (await self.admin.post(self.path + "/restore")).json() == result
            command = launch.call_args.args[0]
            assert command[:2] == [sys.executable, "-I"] and "--light" in command
            assert command[command.index("--models") + 1] == str(models.resolve())
            assert (await self.admin.get(self.preview)).content == self.output
            assert (await self.entry())["restore_issues"] == self.issues
            assert (await self.entry())["restored"] == self.restored
            assert (await self.admin.post(self.path + "/restore")).json()["restored"] == self.restored
            launch.assert_called_once()
        with patch.dict(os.environ, NAIWA_LIGHT_MODELS=""):
            assert "restored" not in await self.entry()
            assert (await self.admin.get(self.preview)).status_code == 409
            assert (await self.admin.post(self.accept, json={})).status_code == 409
        assert not (folder / f"{self.restored}.json").exists()
        assert (await self.entry())["state"] == "waiting"
        self.scenes.write_text(json.dumps({self.digest: {"scene": "both"}}))
        assert "restored" not in await self.entry()
        assert (await self.admin.get(self.preview)).status_code == 409
        assert (await self.admin.post(self.path + "/restore")).status_code == 200
        self.scenes.write_bytes(b"{")
        assert (await self.admin.post(self.accept, json={})).status_code == 503

    async def test_light_batch_uses_shared_review_and_requires_all_weights(self):
        models = self.use_light_models()
        path = "/inbox/restore-jobs"
        selection = {"digests": [self.digest]}
        with patch.dict(os.environ, NAIWA_RESTORE_PYTHON="custom-python"), patch("admin.restore.subprocess.Popen") as launch:
            launch.return_value.__enter__.return_value.poll.return_value = 0
            launch.return_value.__enter__.return_value.stdout.readline.return_value = "keep\n"
            assert (await self.admin.post(path, json=selection)).status_code == 200
            assert (await self.wait_finished())["counts"]["keep"] == 1
            command = launch.call_args.args[0]
            assert command[:2] == ["custom-python", "-I"] and "--light" in command and "--worker" in command
            assert command[command.index("--out") + 1] == str(self.root.resolve() / ".restore/light-v10")
            assert command[command.index("--review-dir") + 1] == str(self.root.resolve() / ".restore")
        (models / "model/student/restore_grow2.onnx").unlink()
        assert (await self.admin.post(path, json=selection)).status_code == 503
        assert (await self.admin.post(self.path + "/restore")).status_code == 503
        assert (await self.admin.post(self.path + "/accept", json={})).status_code == 200

    async def test_partial_light_cache_and_negative_suggestion_do_not_block_bulk_approval(self):
        self.use_light_models()
        cache = self.source.parent / ".model.light.jsonl"
        row = {"digest": self.digest, "answer": "no", "review_version": "synthetic"}
        cache.write_bytes(json.dumps(row).encode() + b'\n{"digest":')
        app = create_app(self.root, engine=self.engine, inbox=self.source.parent)
        with patch("admin.opinions.light_version", return_value="synthetic"):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost",
                                   headers={"X-Naiwa-Admin": "1"}) as client:
                entry = (await client.get("/inbox")).json()["pictures"][0]
                assert entry["model"]["answer"] == "no" and entry["state"] == "waiting"
                assert (await client.post(self.path + "/accept?bulk=true", json={})).status_code == 200

    async def test_import_does_not_republish_the_original_after_restoration(self):
        assert (await self.admin.post(self.path + "/restore")).status_code == 200
        item_id = (await self.admin.post(self.accept, json={})).json()["id"]
        for file in (self.root / "original").iterdir():
            if file.read_bytes() == self.original:
                file.rename(self.root / "offline.jpg")
        headers = {"content-type": "application/octet-stream", "x-digest": self.digest, "x-metadata": "{}"}
        inspected = await self.admin.post("/inspect", content=self.original, headers=headers)
        imported = await self.admin.post("/import", content=self.original, headers=headers)
        assert imported.status_code == 404
        assert inspected.json()["existing"]["id"] == item_id
        assert len((await self.admin.get("/library")).json()["items"]) == 1
        assert (await self.entry())["state"] == "accepted"

    async def test_old_scene_decision_is_rechecked(self):
        folder = self.root / ".restore"
        folder.mkdir()
        (folder / f"{self.digest}.json").write_bytes(b'{"issues":[]}')
        result = await self.admin.post(self.path + "/restore")
        assert result.json()["restored"] == self.restored

    async def test_manual_scene_overrides_model_without_rescanning(self):
        self.scenes.parent.mkdir()
        self.scenes.write_text(json.dumps({self.digest: {"scene": "enhance"}}))
        assert (await self.entry())["restore_issues"] == ["unclear"]

        self.scenes.with_name(f"{self.digest}.json").write_bytes(b'{"version":2,"issues":["watermark"]}')
        self.scenes.write_text(json.dumps({self.digest: {"scene": "keep"}}))
        assert (await self.entry())["restore_issues"] == []
        with patch("admin.restore.preview", side_effect=AssertionError("unexpected inference")):
            assert (await self.admin.post(self.path + "/accept?bulk=true", json={})).status_code == 200

    async def test_cached_preview_tracks_review_addition_box_changes_and_removal(self):
        assert (await self.admin.post(self.path + "/restore")).status_code == 200
        for left in (0, 1):
            review = {"scene": "both", "box": [left, 4, 48, 40]}
            self.scenes.write_text(json.dumps({self.digest: review}))
            assert (await self.admin.get(self.preview)).status_code == 409
            assert (await self.admin.post(self.accept, json={})).status_code == 409
            response = await self.admin.post(self.path + "/restore")
            assert response.json() == {"issues": self.issues, "restored": self.restored}
            assert (await self.admin.get(self.preview)).content == self.output
        self.scenes.unlink()
        assert "restore_issues" not in await self.entry()
        assert (await self.admin.get(self.preview)).status_code == 409
        assert (await self.admin.post(self.accept, json={})).status_code == 409

    async def test_invalid_review_file_blocks_stale_repair_but_not_original(self):
        assert (await self.admin.post(self.path + "/restore")).status_code == 200
        self.scenes.write_bytes(b'{')
        assert (await self.entry())["state"] == "waiting"
        assert (await self.admin.post(self.path + "/restore")).status_code == 503
        assert (await self.admin.post(self.accept, json={})).status_code == 503
        assert (await self.admin.post("/inbox/restore-jobs", json={"digests": [self.digest]})).status_code == 503
        assert (await self.admin.post(self.path + "/accept", json={})).status_code == 200

    async def test_malformed_scenes_and_caches_leave_bulk_review_available(self):
        self.scenes.parent.mkdir()
        self.scenes.write_bytes(b"[" * 2000)
        (self.source.parent / ".model.jsonl").write_bytes(b'{"answer":false}\n{\xff')
        entry = await self.entry()
        assert entry["state"] == "waiting" and entry["model"] is None and "restore_issues" not in entry
        assert (await self.admin.post(self.path + "/restore")).status_code == 503
        assert (await self.admin.post(self.path + "/accept?bulk=true", json={})).status_code == 200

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
        assert "restore_issues" not in await self.entry()
        report.write_bytes(b'{"issues":["unknown"]}')
        assert "restore_issues" not in await self.entry()
        self.issues = []
        response = await self.admin.post(self.path + "/restore")
        assert response.json() == {"issues": [], "restored": None}
        assert (await self.entry())["restore_issues"] == []
        assert (await self.admin.post(self.accept, json={})).status_code == 409
        assert (await self.admin.put(self.path, json={"reason": "不合适"})).status_code == 200
        assert (await self.admin.post(self.path + "/restore")).status_code == 409

    async def test_flagged_repair_needs_explicit_approval_but_no_second_scan(self):
        assert (await self.admin.post(self.path + "/restore")).status_code == 200
        record_scan(self.root, self.restored, ["watermark"])
        assert (await self.entry())["state"] == "waiting"
        assert not (await self.admin.get("/library")).json()["items"]
        with patch("admin.restore.preview", side_effect=AssertionError("unexpected inference")):
            result = await self.admin.post(self.accept, json={})
        assert result.status_code == 200
        assert (await self.admin.get(f"/library/{result.json()['id']}/image")).content == self.output

    async def test_library_preview_checks_current_version(self):
        item_id = (await self.admin.post(self.path + "/accept", json={})).json()["id"]
        path = f"/library/{item_id}"
        assert (await self.admin.post(f"{path}/restore?digest={self.restored}")).status_code == 409
        response = await self.admin.post(f"{path}/restore?digest={self.digest}")
        assert response.json() == {"issues": self.issues, "restored": self.restored}
        assert (await self.admin.get(f"{path}/image")).content == self.original
        assert (await self.admin.get(self.preview)).content == self.output
        headers = {"content-type": "application/octet-stream", "x-previous-digest": self.digest}
        url = f"{path}/image?restored={self.restored}"
        assert (await self.admin.put(url, content=self.original, headers=headers)).status_code == 409
        self.scenes.write_text(json.dumps({self.digest: {"scene": "keep"}}))
        assert (await self.admin.put(url, content=self.output, headers=headers)).status_code == 409
        self.scenes.unlink()
        original = self.root / "original" / f"{item_id}.jpg"
        original.write_bytes(picture(33, "JPEG"))
        assert (await self.admin.put(url, content=self.output, headers=headers)).status_code == 409
        original.write_bytes(self.original)

        def change_review_during_prepare(raw, digest):
            files = prepare(raw, digest)
            self.scenes.write_text(json.dumps({self.digest: {"scene": "keep"}}))
            return files

        with patch("admin.manage.prepare", change_review_during_prepare):
            assert (await self.admin.put(url, content=self.output, headers=headers)).status_code == 409
        self.scenes.unlink()
        assert (await self.admin.put(url, content=self.output, headers=headers)).status_code == 200
        inspected = await self.admin.post("/inspect", content=self.original, headers=headers)
        assert inspected.json()["existing"]["id"] == item_id
        headers["x-previous-digest"] = self.restored
        assert (await self.admin.put(f"{path}/image", content=self.original, headers=headers)).status_code == 200
        assert (await self.admin.get(f"{path}/image")).content == self.original

    async def test_every_restored_source_stays_linked_to_its_item(self):
        assert (await self.admin.post(self.path + "/restore")).status_code == 200
        item_id = (await self.admin.post(self.accept, json={})).json()["id"]
        path = f"/library/{item_id}/image"
        headers = {"content-type": "application/octet-stream", "x-previous-digest": self.restored}
        other = picture(400, "PNG")
        assert (await self.admin.put(path, content=other, headers=headers)).status_code == 200
        digest = sha256(other).hexdigest()
        headers["x-previous-digest"] = digest
        url = f"{path}?restored={self.restored}"
        assert (await self.admin.put(url, content=self.output, headers=headers)).status_code == 409
        assert not (self.root / ".restore" / f"{digest}.json").exists()
        with patch.multiple(self, original=other, digest=digest):
            assert (await self.admin.post(f"/library/{item_id}/restore?digest={digest}")).status_code == 200
        result = await self.admin.put(url, content=self.output, headers=headers)
        assert result.status_code == 200
        for raw in (other, self.original):
            inspected = await self.admin.post("/inspect", content=raw, headers=headers)
            assert inspected.json()["existing"]["id"] == item_id

    async def test_model_failure_leaves_original_available(self):
        with patch.dict(os.environ, NAIWA_YOLO_MODELS=str(self.root / "missing")):
            assert (await self.admin.post(self.path + "/restore")).status_code == 503
        with patch("admin.restore._run_preview", side_effect=subprocess.TimeoutExpired("model", 1)):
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
        worker.poll.return_value = 0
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

    async def test_running_batch_cannot_veto_manual_approval(self):
        started, release = Event(), Event()

        def first():
            started.set()
            assert release.wait(10)
            return "erase\n"

        with patch("admin.restore.subprocess.Popen") as launch:
            launch.return_value.__enter__.return_value.poll.return_value = 0
            launch.return_value.__enter__.return_value.stdout.readline.side_effect = first
            job = await self.admin.post("/inbox/restore-jobs", json={"digests": [self.digest]})
            assert job.status_code == 200
            try:
                assert await asyncio.to_thread(started.wait, 5)
                result = await self.admin.post(self.path + "/accept?bulk=true", json={})
                assert result.status_code == 200
            finally:
                release.set()
            assert (await self.wait_finished())["state"] == "done"
        assert (await self.admin.get(f"/library/{result.json()['id']}/image")).content == self.original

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
        worker.poll.return_value = 0
        worker.stdout.readline.side_effect = lambda: next(lines)
        with patch("admin.restore.subprocess.Popen") as launch:
            launch.return_value.__enter__.return_value = worker
            started = (await self.admin.post(path, json=selection)).json()
            assert started["total"] == 1 and started["state"] == "running"
            try:
                assert await asyncio.to_thread(entered["detecting"].wait, 5)
                # 收到首条进度前，任务处于加载中。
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

                # 等待工作线程读到保存进度。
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
        report.write_text(json.dumps({
            "version": restore.REPORT_VERSION, "issues": self.issues, "restored": self.restored}))
        with patch.dict(os.environ, NAIWA_YOLO_MODELS=str(self.root / "missing")):
            assert (await self.admin.post(self.path + "/restore")).json()["restored"] == self.restored
            png.write_bytes(self.original)
            assert (await self.admin.post(self.path + "/restore")).status_code == 503
            assert (await self.admin.get(self.preview)).status_code == 409
            jpeg = picture(96, "JPEG")
            digest = sha256(jpeg).hexdigest()
            png.write_bytes(jpeg)
            report.write_text(json.dumps({
                "version": restore.REPORT_VERSION, "issues": self.issues, "restored": digest}))
            assert (await self.admin.post(self.path + f"/accept?restored={digest}", json={})).status_code == 409
            assert (await self.admin.post(self.path + "/accept", json={})).status_code == 200


@pytest.mark.parametrize(("compression", "pixel"), [
    (None, None), (1, None), (1, (126, 125, 125, 255)), (1, (125, 125, 125, 254)),
], ids=["identical", "recompressed", "rgb-changed", "alpha-changed"])
def test_restore_writes_require_a_pixel_change(tmp_path, monkeypatch, compression, pixel):
    root, inbox = tmp_path / "media", tmp_path / "inbox"
    inbox.mkdir()
    source = inbox / "sample.png"
    image = Image.new("RGBA", (128, 129), (125, 125, 125, 255))
    image.save(source, **({"compress_level": compression} if compression else {}))
    original = source.read_bytes()
    digest = sha256(original).hexdigest()

    def erase(image, *, verify=False):
        # 保守修复和单个像素变化都保留原尺寸，复检仍提示残留。
        if pixel and not verify:
            image.putpixel((127, 128), pixel)
        return image

    def run_model(args, env):
        process(original, Path(args[args.index("--out") + 1]), erase, None, False, light=True)

    monkeypatch.setattr(restore, "_command", lambda light: ([], {}))
    monkeypatch.setattr(restore, "_run_preview", run_model)
    with store(root) as engine, TestClient(
        create_app(root, engine=engine, inbox=inbox), base_url="http://localhost", headers={"X-Naiwa-Admin": "1"},
    ) as client:
        path = f"/inbox/{digest}"
        report = client.post(path + "/restore").raise_for_status().json()
        restored = report["restored"]
        assert report.get("unchanged", False) is (pixel is None)
        assert report["residual_watermark"] is True
        assert (digest == restored) is (compression is None)
        output = client.get(f"/restored/{digest}/{restored}").raise_for_status().content
        if pixel is None:
            result = client.post(path + "/accept", params={"restored": restored}, json={})
            assert result.status_code == 409 and "未改变" in result.json()["detail"]
        item_id = client.post(path + "/accept", json={}).raise_for_status().json()["id"]
        neighbor = ingest(picture(64, "JPEG"), Metadata(), root, engine).id
        with Session(engine) as db, db.begin():
            version = db.get_one(ArchiveItem, item_id).media_version
            db.add(SimilarMeme(meme_id=item_id, similar_id=neighbor, position=0))

        path = f"/library/{item_id}"
        assert client.post(path + "/restore", params={"digest": digest}).json() == report
        if pixel is None:
            monkeypatch.setattr("admin.manage.prepare", lambda *_: pytest.fail("未改变的预览不应准备换图文件"))
        result = client.put(path + "/image", params={"restored": restored}, content=output,
                            headers={"content-type": "application/octet-stream", "x-previous-digest": digest})
        with Session(engine) as db:
            item = db.get_one(ArchiveItem, item_id)
            rank = db.get(SimilarMeme, (item_id, neighbor))
            history = db.get(RestoreSource, digest)
            if pixel is None:
                assert result.status_code == 409 and "未改变" in result.json()["detail"]
                assert item.media_version == version and item.sha256 == digest
                assert rank and rank.position == 0 and history is None
                assert client.get(path + "/image").content == original
            else:
                assert result.status_code == 200
                assert item.media_version != version and item.sha256 == restored
                assert rank is None and history and history.meme_id == item_id
                assert client.get(path + "/image").content == output


def test_unchanged_preview_normalizes_orientation_and_color_mode():
    source = Image.new("RGB", (48, 64), "white")
    source.putpixel((2, 4), (10, 20, 30))
    exif = Image.Exif()
    exif[274] = 6
    original, preview = BytesIO(), BytesIO()
    source.save(original, "PNG", exif=exif)
    source.transpose(Image.Transpose.ROTATE_270).convert("RGBA").save(preview, "PNG")
    assert restore._unchanged(original.getvalue(), preview.getvalue())


def test_worker_cleanup_preserves_request_timeout():
    with patch("admin.restore.subprocess.Popen") as launch:
        worker = launch.return_value.__enter__.return_value
        worker.poll.return_value = None
        worker.wait.return_value = -9
        with pytest.raises(subprocess.TimeoutExpired), restore._worker(["worker"], {}):
            raise subprocess.TimeoutExpired("worker", 300)
        worker.wait.assert_called_once()
        with pytest.raises(RuntimeError, match="异常退出"), restore._worker(["worker"], {}):
            pass


@pytest.mark.parametrize(("child", "completed"), [
    ("import time; time.sleep(2); print('keep', flush=True)", 0),
    ("import time; print('keep', flush=True); time.sleep(2)", 1),
])
def test_worker_timeout_covers_reply_and_shutdown(tmp_path, child, completed):
    launcher = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"
    jobs = restore.Jobs(tmp_path)

    def timer(_, kill):
        # In the shutdown case, let both interpreters start and send the first reply.
        return Timer(5 if completed and jobs.status().completed == 0 else 0.75, kill)

    with (patch("admin.restore._command", return_value=([sys.executable, "-c", launcher], os.environ.copy())),
          patch("admin.restore.Timer", timer)):
        jobs.start({"a" * 64: tmp_path / "image.png"})
        for _ in range(150):
            job = jobs.status()
            if job.state != "running":
                break
            Event().wait(0.05)
    assert job.state == "failed" and job.error and "超时" in job.error
    assert job.completed == completed


def test_backup_excludes_restore_workspace(tmp_path):
    source = tmp_path / "library"
    for name in (".restore/tmp/source.jpg", "original/1.jpg", "original/.restore/old.png"):
        file = source / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"image")

    def dump(*args):
        Path(args[-1]).write_bytes(b"dump")

    with (patch("scripts.backup.storage_root", return_value=source),
          patch("scripts.backup.BACKUPS", tmp_path / "backups"),
          patch("scripts.backup.create_engine"), patch("scripts.backup.utility", side_effect=dump)):
        saved = backup()
    assert {Path(key).as_posix() for key in inventory(saved)} == {"archive.dump", "media/original/1.jpg", "media/original/.restore/old.png"}


@pytest.mark.parametrize("bulk", [False, True])
@pytest.mark.parametrize("report", [
    None, "{", "{}", '{"version":3,"issues":[]}',
    json.dumps({"version": restore.REPORT_VERSION, "issues": ["watermark"]}),
    json.dumps({"version": restore.REPORT_VERSION, "issues": [], "failed": True}),
    json.dumps({"version": restore.REPORT_VERSION, "issues": [], "restored": "invalid"}),
])
def test_manual_approval_of_original_is_independent_of_reports(tmp_path, bulk, report):
    root = tmp_path / "library"
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    raw = picture(96, "JPEG")
    digest = sha256(raw).hexdigest()
    (inbox / "sample.jpg").write_bytes(raw)
    if report is not None:
        (root / ".restore").mkdir(parents=True)
        (root / ".restore" / f"{digest}.json").write_text(report)

    async def check(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost",
                               headers={"X-Naiwa-Admin": "1"}) as client:
            entry = (await client.get("/inbox")).json()["pictures"][0]
            assert entry["state"] == "waiting"
            if report and "watermark" in report:
                assert entry["restore_issues"] == ["watermark"]
            else:
                assert "restore_issues" not in entry
            result = await client.post(f"/inbox/{digest}/accept", params={"bulk": bulk}, json={})
            assert result.status_code == 200, result.text
            assert (await client.get(f"/library/{result.json()['id']}/image")).content == raw
            assert (await client.post(f"/inbox/{digest}/accept", params={"bulk": bulk}, json={})).status_code == 409

    with store(root) as engine, patch("admin.restore.preview", side_effect=AssertionError("unexpected inference")):
        asyncio.run(check(create_app(root, engine=engine, inbox=inbox)))
