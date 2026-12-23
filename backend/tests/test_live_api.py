"""Run v1 against migrated SQLite stores, including edits from another process."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from urllib.parse import quote

from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from admin.server import create_app as create_admin
from app.database import database
from app.main import create_app
from app.models import ArchiveItem, VisitorLike
from app.services.ingest import Metadata, ingest
from scripts.export_contract import DOCS


def migrate(root: Path, revision="head"):
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.attributes["storage_root"] = root
    command.upgrade(config, revision)


def client(app, cookies=None):
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost/api/v1/", cookies=cookies)


class TestLiveAPI(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        migrate(self.root)
        self.app = create_app(self.root)
        lifespan = self.app.router.lifespan_context(self.app)
        await self.enterAsyncContext(lifespan)
        self.api = await self.enterAsyncContext(client(self.app))

    def add_image(self, name="1.jpg", tags=(), series=None):
        data = (DOCS / "mock/images" / name).read_bytes()
        result = ingest(data, Metadata(tag=list(tags), series=series), self.root, self.app.state.engine)
        assert result.status == "imported"
        return result.id

    async def test_openapi_and_empty_collection(self):
        contract = json.loads((DOCS / "openapi.json").read_bytes())
        live = (await self.api.get("http://localhost/openapi.json")).json()
        # Only the human-readable mode description differs from the fixture.
        live["info"]["description"] = contract["info"]["description"]
        assert live == contract
        for path in ("memes", "me/likes"):
            assert (await self.api.get(path)).json() == {
                "data": [], "liked_ids": [], "total": 0, "next_cursor": None,
            }
        for path in ("tags", "series"):
            assert (await self.api.get(path)).json() == {"data": []}
        assert (await self.api.put("memes/1/like")).status_code == 404
        assert not self.api.cookies
        assert (await self.api.get("http://localhost/library")).status_code == 404

    async def test_admin_import_and_edit_are_immediately_visible(self):
        raw = (DOCS / "mock/images/2.png").read_bytes()
        before = {"tag": ["A_%", "模式"], "series": "系列A"}
        after = {"tag": ["经典", "大笑"], "series": None}
        admin = create_admin(self.root)
        async with admin.router.lifespan_context(admin), AsyncClient(
            transport=ASGITransport(app=admin), base_url="http://localhost",
            headers={"X-Naiwa-Admin": "1"},
        ) as manager:
            response = await manager.post("/import", content=raw, headers={
                "Content-Type": "application/octet-stream", "X-Digest": sha256(raw).hexdigest(),
                "X-Metadata": quote(json.dumps(before)),
            })
            assert response.json()["id"] == 1
            detail = await self.api.get("memes/1")
            assert detail.json()["data"] == {"id": 1, "likes": 0, **before}
            assert (await self.api.get("memes/1/image")).content == raw
            assert (await self.api.get("memes/1/image?size=320")).content == (self.root / "320/1.png").read_bytes()
            assert (await self.api.get("memes/1/image?size=640")).content == (self.root / "640/1.png").read_bytes()
            assert (await self.api.get("memes?q=a_%25")).json()["total"] == 1
            await self.api.put("memes/1/like")
            edit = await manager.put("/library/1", json={"previous": before, "metadata": after})
            assert edit.status_code == 200
        assert (await self.api.get("memes?q=%25")).json()["total"] == 0
        page = (await self.api.get("memes?tag=经典&tag=大笑")).json()
        assert page["data"] == [{"id": 1, "likes": 1, **after}]
        assert page["liked_ids"] == [1]
        assert (await self.api.get("series")).json()["data"] == []
        assert {t["name"] for t in (await self.api.get("tags")).json()["data"]} == set(after["tag"])

    async def test_likes_survive_restarts_and_concurrent_writes(self):
        self.add_image()
        self.add_image("2.png")
        url = "memes/1/like"
        first = await self.api.put(url)
        assert first.json()["data"] == {"id": 1, "likes": 1, "liked": True}
        token = self.api.cookies["naiwa_visitor"]
        second_app = create_app(self.root)
        async with second_app.router.lifespan_context(second_app), client(
            second_app, self.api.cookies
        ) as same, client(second_app) as other:
            assert (await same.get("me/likes")).json()["liked_ids"] == [1]
            assert (await other.get("me/likes")).json()["liked_ids"] == []
            await other.put(url)
            for verb, count in (("PUT", 2), ("DELETE", 1), ("PUT", 2)):
                responses = await asyncio.gather(*[
                    api.request(verb, url) for api in [self.api, same] * 4
                ])
                assert all(res.json()["data"]["likes"] == count for res in responses)
                assert all("set-cookie" not in res.headers for res in responses)
            assert (await same.get("memes?sort=likes")).json()["data"][0]["id"] == 1
            assert (await same.put("memes/2/like")).json()["data"]["likes"] == 1
            page = (await same.get("me/likes?limit=1")).json()
            assert page["liked_ids"] == [2] and page["total"] == 2
            page2 = (await same.get("me/likes", params={"cursor": page["next_cursor"]})).json()
            assert page2["liked_ids"] == [1]
        with Session(self.app.state.engine) as db:
            owners = db.scalars(select(VisitorLike.visitor_hash)).all()
            assert len(owners) == 3 and token not in owners

    async def test_more_writes_than_worker_slots(self):
        self.add_image()
        path = "memes/1/like"
        await self.api.put(path)
        # Queued requests must not hold locks while waiting for the handler.
        responses = await asyncio.gather(*(self.api.put(path) for _ in range(55)))
        assert all(r.status_code == 200 and r.json()["data"]["likes"] == 1 for r in responses)

    async def test_missing_media_and_large_ids(self):
        self.add_image("3.jpg")
        thumb = await self.api.get("memes/1/image?size=320")
        assert thumb.content == (self.root / "original/1.jpg").read_bytes()
        (self.root / "original/1.jpg").unlink()
        for path in ["memes/1/image", "memes/" + "9" * 30]:
            response = await self.api.get(path)
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "NOT_FOUND"
        assert (await self.api.get("memes?q=" + "9" * 30)).json()["total"] == 0

    async def test_upgrade_preserves_existing_rows_without_seed_data(self):
        older = self.root / "old"
        migrate(older, "0001_archive")
        engine = database(older)
        raw = (DOCS / "mock/images/1.jpg").read_bytes()
        ingest(raw, Metadata(tag=["保留"]), older, engine)
        with Session(engine) as db, db.begin():
            db.get(ArchiveItem, 1).likes = 7
        engine.dispose()
        missing = create_app(older)
        with self.assertRaisesRegex(RuntimeError, "Migrate Database"):
            async with missing.router.lifespan_context(missing):
                pass
        migrate(older)
        new = create_app(older)
        async with new.router.lifespan_context(new), client(new) as api:
            page = (await api.get("memes")).json()
            assert page["data"] == [{"id": 1, "tag": ["保留"], "series": None, "likes": 7}]
            assert (await api.get("memes/1/image")).content == raw
            assert (await api.put("memes/1/like")).json()["data"]["likes"] == 8
