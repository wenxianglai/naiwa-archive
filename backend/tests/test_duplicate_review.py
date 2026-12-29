import asyncio
from datetime import datetime, timezone
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from admin import duplicates
from admin.server import create_app
from app.models import ArchiveItem, DuplicateCandidate, SimilarMeme
from app.services.duplicates import Adapter, scan_report
from app.services.ingest import Metadata, _store_approved as ingest
from tests.stores import store, clean_scan
from tests.test_admin import ORIGIN
from tests.test_duplicates import WORKER
from tests.test_ingest import sample


class TestDuplicateReview(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch("admin.restore.preview", side_effect=clean_scan))
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.root = self.tmp / "media"
        self.cache = self.tmp / "cache"
        self.engine = self.enterContext(store(self.tmp / "db"))
        for i in range(3):
            ingest(sample((70 + i, 40)), Metadata(name=f"test{i}", tag=["测试"]), self.root, self.engine)
        with Session(self.engine) as db, db.begin():
            db.get_one(ArchiveItem, 1).likes = 9
            db.add(SimilarMeme(meme_id=1, similar_id=2, position=0))
        self.script = self.tmp / "model.py"
        self.script.write_text(WORKER, encoding="utf-8")
        self.adapter = Adapter(Path(sys.executable), self.script, "test-1", 15)
        self.enterContext(patch.object(duplicates, "configured_adapter", return_value=self.adapter))
        self.enterContext(patch.object(duplicates, "report_directory", return_value=self.cache))
        app = create_app(self.root, engine=self.engine)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=app), base_url=ORIGIN, headers={"X-Naiwa-Admin": "1", "Origin": ORIGIN}))

    async def wait(self, expected="done"):
        for _ in range(200):
            job = (await self.client.get("/duplicates/scan")).json()
            if job["state"] not in {"running", "stopping", "publishing"}:
                self.assertEqual(job["state"], expected, job)
                return job
            await asyncio.sleep(0.05)
        raise AssertionError("scan did not finish")

    async def run_scan(self, mode="auto", expected="done"):
        response = await self.client.post("/duplicates/scan", json={"mode": mode})
        self.assertEqual(response.status_code, 202, response.text)
        return await self.wait(expected)

    async def rows(self, status="pending"):
        response = await self.client.get("/duplicates", params={"status": status})
        self.assertEqual(response.status_code, 200)
        return response.json()["items"]

    async def test_review_survives_rescan_and_never_touches_likes_or_recommendations(self):
        self.assertEqual((await self.client.get("/duplicates/scan")).json()["state"], "idle")
        self.assertEqual((await self.run_scan())["pairs"], 1)
        row, = await self.rows()
        self.assertEqual((row["a"]["id"], row["b"]["id"]), (1, 2))
        self.assertEqual(row["a"]["tag"], ["测试"])
        url = f"/duplicates/{row['id']}"
        self.assertEqual((await self.client.get(url)).json(), row)
        old = {"revision": row["revision"]}
        result = await self.client.post(url + "/dismiss", json=old)
        self.assertEqual(result.json()["status"], "dismissed")
        self.assertEqual((await self.client.post(url + "/confirm", json=old)).status_code, 409)
        self.assertTrue((await self.run_scan("report"))["cached"])
        self.assertFalse(await self.rows())
        reviewed, = await self.rows("dismissed")
        self.assertEqual(reviewed["id"], row["id"])
        self.assertIsNotNone(reviewed["reviewed_at"])
        for action, status in [("reopen", "pending"), ("defer", "deferred"), ("confirm", "confirmed")]:
            change = {"revision": reviewed["revision"]}
            reviewed = (await self.client.post(url + "/" + action, json=change)).json()
            self.assertEqual(reviewed["status"], status)
        self.assertEqual((await self.client.post(url + "/merge", json=change)).status_code, 422)
        with Session(self.engine) as db:
            self.assertEqual(db.get_one(ArchiveItem, 1).likes, 9)
            self.assertIsNone(db.get_one(ArchiveItem, 2).deleted_at)
            self.assertEqual(db.scalar(select(SimilarMeme.similar_id)), 2)

    async def test_replacement_and_offline_records(self):
        await self.run_scan()
        row, = await self.rows()
        url = f"/duplicates/{row['id']}"
        response = await self.client.put("/library/1/image", content=sample((120, 40)),
                                         headers={"Content-Type": "application/octet-stream",
                                                  "X-Previous-Digest": row["a"]["digest"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual((await self.client.get(url)).status_code, 404)
        self.assertEqual((await self.client.post(url + "/dismiss", json={"revision": row["revision"]})).status_code, 409)
        await self.run_scan("report", "failed")
        self.assertFalse(await self.rows("all"))
        await self.run_scan()
        new, = await self.rows()
        self.assertNotEqual(new["id"], row["id"])
        with Session(self.engine) as db, db.begin():
            db.get_one(ArchiveItem, 2).deleted_at = datetime.now(timezone.utc)
        self.assertFalse(await self.rows("all"))

    async def test_pagination_and_empty_report(self):
        code = WORKER.replace("score=0.9)]", "score=0.9), dict(a=1,b=3,score=0.97)]")
        self.script.write_text(code, encoding="utf-8")
        await self.run_scan()
        first = (await self.client.get("/duplicates?limit=1")).json()
        self.assertEqual(first["total"], 2)
        self.assertEqual(first["items"][0]["b"]["id"], 3)
        second = (await self.client.get("/duplicates?limit=1&offset=1")).json()
        self.assertEqual(second["items"][0]["b"]["id"], 2)
        self.script.write_text(WORKER.replace("[dict(a=ids[1], b=ids[0], score=0.9)]", "[]"), encoding="utf-8")
        await self.run_scan()
        self.assertEqual(await self.rows("all"), [])

    async def test_guard_missing_model_and_invalid_inputs(self):
        for headers in ({"X-Naiwa-Admin": "0"}, {"Origin": "https://external.invalid"}):
            r = await self.client.post("/duplicates/scan", json={}, headers=headers)
            self.assertEqual(r.status_code, 403)
        for body in ({"script": "remote"}, {"mode": "unknown"}):
            self.assertEqual((await self.client.post("/duplicates/scan", json=body)).status_code, 422)
        with patch.object(duplicates, "configured_adapter", side_effect=ValueError("missing")):
            self.assertEqual((await self.client.post("/duplicates/scan", json={})).status_code, 503)
        self.assertEqual((await self.client.get("/duplicates?limit=0")).status_code, 422)

    async def test_stop_failure_and_retry(self):
        await self.run_scan()
        before = await self.rows()
        self.script.write_text("import time; time.sleep(20)", encoding="utf-8")
        job = (await self.client.post("/duplicates/scan", json={})).json()
        await asyncio.sleep(0.15)
        self.assertEqual((await self.client.post("/duplicates/scan", json={})).status_code, 409)
        stop = "/duplicates/scan/stop"
        self.assertEqual((await self.client.post(stop, json={"id": "old"})).status_code, 409)
        self.assertEqual((await self.client.post(stop, json={"id": job["id"]})).status_code, 200)
        await self.wait("stopped")
        self.script.write_text("raise SystemExit(3)", encoding="utf-8")
        await self.run_scan("full", "failed")
        self.assertEqual(await self.rows(), before)
        self.script.write_text(WORKER, encoding="utf-8")
        await self.run_scan("full")
        self.assertEqual((await self.rows())[0]["id"], before[0]["id"])

    async def test_no_scan_endpoint_in_demo(self):
        app = create_app(self.root, engine=self.engine, duplicate_review=False)
        async with AsyncClient(transport=ASGITransport(app=app), base_url=ORIGIN,
                               headers={"X-Naiwa-Admin": "1"}) as client:
            self.assertEqual((await client.post("/duplicates/scan", json={})).status_code, 404)

    async def test_archive_changed_before_publish(self):
        report, _ = scan_report(self.engine, self.root, self.cache, self.adapter)
        ingest(sample((99, 65)), Metadata(), self.root, self.engine)
        with self.assertRaisesRegex(ValueError, "变化"):
            duplicates.publish(self.engine, report)
        with Session(self.engine) as db:
            self.assertIsNone(db.scalar(select(DuplicateCandidate)))
