import asyncio
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient
from PIL import Image, PngImagePlugin
from sqlalchemy.orm import Session

from admin.server import create_app as admin
from app.main import create_app
from app.models import Submission
from app.services.ingest import ingest, Metadata
from tests.auth_helpers import PASSWORD, signup
from tests.stores import store


def png(color="red"):
    out = BytesIO()
    info = PngImagePlugin.PngInfo()
    info.add_text("private", "GPS-hidden")
    Image.new("RGB", (450, 200), color).save(out, "PNG", pnginfo=info)
    return out.getvalue()


class TestSubmissions(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.engine = self.enterContext(store(self.root))
        site = create_app(self.root, engine=self.engine)
        await self.enterAsyncContext(site.router.lifespan_context(site))
        self.a, self.b = [await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=site), base_url="https://localhost/api/v1/")) for _ in range(2)]
        self.admin = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=admin(self.root, engine=self.engine, inbox=self.root / "inbox")),
            base_url="http://localhost", headers={"X-Naiwa-Admin": "1"}))
        await signup(self.a)
        self.path = "me/submissions"

    async def send(self, data=None, client=None, **headers):
        return await (client or self.a).post(self.path, content=png() if data is None else data,
                                             headers={"Content-Type": "application/octet-stream", **headers})

    async def queue(self):
        return (await self.admin.get("/submissions")).json()["items"]

    async def test_approve_and_public_profile(self):
        receipt = (await self.send()).json()
        assert receipt["status"] == "pending" and receipt["meme_id"] is None
        assert receipt["thumbnail"].startswith("data:image/jpeg;base64,")
        assert (await self.b.get("memes")).json()["total"] == 0
        await signup(self.b, username="其他")
        assert not (await self.b.get(self.path)).json()["data"]
        row, = await self.queue()
        assert row["user_id"] == 1 and row["id"] == receipt["id"]
        thumb = await self.admin.get("/submissions/1/image?thumbnail=true")
        with Image.open(BytesIO(thumb.content)) as im:
            assert max(im.size) == 120
        assert (await self.admin.get("/status")).json()["submissions"] == 1
        assert b"GPS-hidden" not in (await self.admin.get("/submissions/1/image")).content
        body = {"digest": row["digest"], "metadata": {"name": "苹果", "tag": ["红色"]}}
        path = "/submissions/1/review"
        assert (await self.admin.post(path, json={**body, "user_id": 2})).status_code == 422
        assert (await self.admin.post(path, json={**body, "digest": "stale"})).status_code == 409
        assert (await self.admin.post(path, json=body)).json() == {"status": "accepted", "meme_id": 1}
        assert (await self.admin.post(path, json=body)).status_code == 409
        url = "me/notifications?include_reviews=true"
        result, = (await self.a.get(url)).json()["data"]
        assert result["kind"] == "submission_review" and result["outcome"] == "approved"
        assert result["meme_id"] == 1 and result["name"] == "苹果" and result["submission_id"] == 1
        assert not (await self.b.get(url)).json()["data"]
        assert (await self.admin.get("/submissions/1/image")).status_code == 404
        assert (await self.admin.get("/status")).json()["submissions"] == 0
        assert (await self.b.get("memes/1/people")).json()["contributor"] is None
        mine, = (await self.a.get(self.path)).json()["data"]
        assert mine["name"] == "苹果" and mine["meme_id"] == 1 and mine["thumbnail"] is None
        await self.a.patch("me", json={"profile_public": True})
        page = (await self.b.get("users/1?tab=post")).json()
        assert page["profile"]["posts"] == 1 and page["data"][0]["picture"]["id"] == 1
        assert (await self.b.get("memes/1/people")).json()["contributor"]["id"] == 1
        assert (await self.send()).status_code == 409
        assert b"GPS-hidden" not in (self.root / "original/1.png").read_bytes()
        assert (self.root / "320/1.png").is_file()

    async def test_reject_and_delete_account(self):
        await self.send()
        assert (await self.send()).status_code == 409
        row, = await self.queue()
        body = {"digest": row["digest"], "reason": "请上传清晰版本"}
        assert (await self.admin.post("/submissions/1/review", json=body)).is_success
        mine, = (await self.a.get(self.path)).json()["data"]
        assert mine["status"] == "rejected" and mine["reason"] == body["reason"]
        result, = (await self.a.get("me/notifications?include_reviews=true")).json()["data"]
        assert result["kind"] == "submission_review" and result["outcome"] == "rejected"
        assert result["reason"] == body["reason"] and result["meme_id"] is None and result["submission_id"] == 1
        assert (await self.a.get(self.path + "?focus=1")).json()["data"][0] == mine
        assert not await self.queue()
        with Session(self.engine) as db:
            assert db.get(Submission, 1).payload is None
        assert (await self.send()).is_success
        assert (await self.a.request("DELETE", "me", json={"current_password": PASSWORD})).is_success
        assert not await self.queue()
        assert (await self.admin.post("/submissions/2/review", json=body)).status_code == 409

    async def test_no_duplicate_takeover_or_partial_write(self):
        await self.send()
        row, = await self.queue()
        body = {"digest": row["digest"], "metadata": {}}
        with patch("admin.submissions.publish", side_effect=OSError("disk full")), self.assertRaises(OSError):
            await self.admin.post("/submissions/1/review", json=body)
        assert (await self.b.get("memes")).json()["total"] == 0
        ingest(png(), Metadata(), self.root, self.engine)
        assert (await self.admin.post("/submissions/1/review", json=body)).status_code == 409
        assert len(await self.queue()) == 1
        assert (await self.admin.get("/library")).json()["items"][0]["contributor_id"] is None

    async def test_concurrent_decisions_and_pending_limit(self):
        with patch("app.api.submissions.auth.check_throttle"):
            for i in range(10):
                assert (await self.send(png((0, 0, i)))).is_success
            assert (await self.send(png("yellow"))).status_code == 429
        first = (await self.queue())[0]
        results = await asyncio.gather(*[
            self.admin.post("/submissions/1/review", json={"digest": first["digest"], "metadata": {}})
            for _ in range(2)
        ])
        assert sorted(answer.status_code for answer in results) == [200, 409]
        assert (await self.b.get("memes")).json()["total"] == 1
        assert len(await self.queue()) == 9

    async def test_validation(self):
        assert (await self.send(client=self.b)).status_code == 401
        assert (await self.b.get(self.path)).status_code == 401
        assert (await self.send(Origin="https://invalid.example")).status_code == 403
        assert (await self.a.post(self.path, json={"user_id": 1})).status_code == 415
        assert (await self.send(b"bad")).status_code == 422
        assert (await self.send(b"x" * (5 * 1024 * 1024 + 1))).status_code == 413
        assert not await self.queue()
