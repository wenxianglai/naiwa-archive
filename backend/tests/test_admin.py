import asyncio
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

from httpx import AsyncClient, ASGITransport
from PIL import Image
from sqlalchemy import event, func, insert
from sqlalchemy.orm import Session

from admin.server import create_app
from tests.stores import store
from app.models import ArchiveItem

ORIGIN = "http://127.0.0.1:8765"
RAW = {"Content-Type": "application/octet-stream"}
ORIGINAL = {"tag": ["经典", "大笑"], "series": "黑板前"}
CHANGE = {"tag": ["艺术", "艺术", " 经典 "], "series": None}


class TestAdmin(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.engine = self.enterContext(store(self.root))
        self.server = create_app(self.root, engine=self.engine, inbox=self.root / "queue" / "inbox")
        self.client = AsyncClient(transport=ASGITransport(app=self.server), base_url=ORIGIN,
                                  headers={"X-Naiwa-Admin": "1", "Origin": ORIGIN})
        self.addAsyncCleanup(self.client.aclose)
        buf = BytesIO()
        with Image.new("RGBA", (720, 420)) as sample:
            sample.save(buf, "PNG")
        self.raw = buf.getvalue()
        self.digest = sha256(self.raw).hexdigest()

    async def inspect(self):
        return (await self.client.post("/inspect", content=self.raw, headers=RAW)).json()

    async def insert(self, metadata=ORIGINAL, digest=None):
        if digest is None:
            digest = (await self.inspect())["digest"]
        await self.client.post("/inbox?name=test.png", content=self.raw, headers=RAW)
        return await self.client.post(f"/inbox/{digest}/accept", json=metadata)

    async def test_admin_is_separate_and_local(self):
        assert (await self.client.get("/status")).status_code == 200
        assert (await self.client.get("/api/v1/memes")).status_code == 404
        assert (await self.client.get("/library", headers={"Host": "example.com"})).status_code == 400
        for extra in ({"Origin": "https://example.com"}, {"X-Naiwa-Admin": ""}):
            assert (await self.client.post("/inspect", headers=extra)).status_code == 403

    async def test_inspect_import_and_reimport(self):
        preview = await self.inspect()
        assert (preview["width"], preview["height"], preview["extension"]) == (720, 420, "png")
        assert not (await self.client.get("/library")).json()["items"]
        assert (await self.insert()).json()["status"] == "imported"
        assert (await self.inspect())["existing"]["id"] == 1
        assert (await self.insert(CHANGE)).status_code == 409
        assert (await self.inspect())["existing"]["tag"] == ORIGINAL["tag"]
        assert (await self.client.get("/library/1/image")).content == self.raw
        thumb = await self.client.get("/library/1/image?size=320")
        with Image.open(BytesIO(thumb.content)) as img:
            assert img.width == 320

    async def test_library_keeps_tags_and_order_across_batches(self):
        await self.insert()
        with self.engine.begin() as conn:
            conn.execute(insert(ArchiveItem), [
                dict(sha256=f"{i:064x}", extension="jpg", width=10, height=10, file_size=100)
                for i in range(500)
            ])
        reads = []

        @event.listens_for(self.engine, "before_cursor_execute")
        def record(conn, cursor, statement, parameters, context, many):
            if statement.startswith("SELECT"):
                reads.append(statement)

        items = (await self.client.get("/library")).json()["items"]
        assert [item["id"] for item in items] == list(range(501, 0, -1))
        assert items[0]["tag"] == [] and items[0]["series"] is None
        assert items[-1]["tag"] == ORIGINAL["tag"] and items[-1]["series"] == ORIGINAL["series"]
        assert len(reads) == 1

    async def test_concurrent_previews(self):
        await self.insert()
        reads = []

        @event.listens_for(self.engine, "before_cursor_execute")
        def record(conn, cursor, statement, parameters, context, many):
            if statement.startswith("SELECT") and "FROM memes" in statement:
                reads.append(statement)

        responses = await asyncio.gather(*(
            self.client.get(f"/library/{item}/image?size=320") for item in [1, 1, 999] * 6
        ))
        assert [response.status_code for response in responses] == [200, 200, 404] * 6
        assert len(reads) == 1

    async def test_previews_follow_trash_merges_and_missing_files(self):
        await self.insert()
        with Session(self.engine) as db, db.begin():
            db.get_one(ArchiveItem, 1).deleted_at = func.now()
            db.add(ArchiveItem(width=720, height=420, file_size=50, extension="png",
                               sha256="a" * 64, merged_into_id=1, media_owner_id=1))
        trash, merged, oversized, original = await asyncio.gather(
            self.client.get("/library/1/image?size=320"),
            self.client.get("/library/2/image?size=320"),
            self.client.get(f"/library/{2**63}/image?size=320"),
            self.client.get("/library/1/image"),
        )
        assert trash.content == (self.root / "320/1.png").read_bytes()
        assert merged.status_code == oversized.status_code == 404
        assert original.content == self.raw
        with Session(self.engine) as db, db.begin():
            row = db.get_one(ArchiveItem, 2)
            row.merged_into_id = None
            row.media_owner_id = None
        missing = await self.client.get("/library/2/image?size=320")
        assert missing.status_code == 404 and missing.json()["detail"] == "图片文件缺失"

    async def test_review_pending_is_not_in_trash(self):
        await self.insert()
        with Session(self.engine) as db, db.begin():
            row = db.get_one(ArchiveItem, 1)
            row.deleted_at = func.now()
            row.review_pending = True
        library = (await self.client.get("/library")).json()
        assert library["items"] == library["trash"] == []

    async def test_stale_restore_with_pending_review_keeps_entire_batch_hidden(self):
        await self.insert()
        with Session(self.engine) as db, db.begin():
            db.get_one(ArchiveItem, 1).deleted_at = func.now()
            db.add(ArchiveItem(width=720, height=420, file_size=50, extension="png",
                               sha256="a" * 64, deleted_at=func.now()))
        trash = (await self.client.get("/library")).json()["trash"]
        rows = [{"id": row["id"], "digest": row["digest"],
                 "previous": {"tag": row["tag"], "series": row["series"]}} for row in trash]
        assert {row["id"] for row in rows} == {1, 2}
        with Session(self.engine) as db, db.begin():
            db.get_one(ArchiveItem, 2).review_pending = True
        response = await self.client.post("/batch", json={"action": "restore", "rows": rows})
        assert response.status_code == 409
        library = (await self.client.get("/library")).json()
        assert library["items"] == []
        assert [row["id"] for row in library["trash"]] == [1]
        with Session(self.engine) as db:
            assert db.get_one(ArchiveItem, 2).review_pending

    async def test_bad_import(self):
        for raw in (b"invalid", b""):
            response = await self.client.post("/inspect", headers=RAW, content=raw)
            assert (response.status_code, response.json()["detail"]) == (422, "无法读取，请使用完整的静态 JPEG 或 PNG")
        assert (await self.client.post("/import", content=self.raw, headers=RAW)).status_code == 404
        assert (await self.insert(digest="0" * 64)).status_code == 409
        assert (await self.insert({"likes": 99})).status_code == 422
        assert not (await self.client.get("/library")).json()["items"]

    async def test_edit_preserves_files_likes_and_id(self):
        await self.insert()
        engine = self.engine
        with Session(engine) as db, db.begin():
            db.get_one(ArchiveItem, 1).likes = 17
        snapshots = {p: p.read_bytes() for p in self.root.glob("*/*.png")}
        body = {"digest": self.digest, "previous": ORIGINAL, "metadata": CHANGE}
        response = await self.client.put("/library/1", json=body)
        assert response.status_code == 200
        async with AsyncClient(transport=ASGITransport(app=create_app(self.root, engine=self.engine)), base_url=ORIGIN) as other:
            item, = (await other.get("/library")).json()["items"]
        assert (item["id"], item["tag"], item["series"], item["likes"]) == (1, ["艺术", "经典"], None, 17)
        assert len(snapshots) == 3
        assert {p: p.read_bytes() for p in self.root.glob("*/*.png")} == snapshots

    async def test_reject_stale_and_invalid_edits(self):
        await self.insert()
        body = {"digest": self.digest, "previous": ORIGINAL, "metadata": CHANGE}
        assert (await self.client.put("/library/99", json=body)).status_code == 404
        for wrong in ({"likes": 9}, {"tag": [" "]}, {"series": "蛙" * 41}):
            response = await self.client.put("/library/1", json={**body, "metadata": wrong})
            assert response.status_code == 422
        assert (await self.client.put("/library/1", json=body)).status_code == 200
        response = await self.client.put("/library/1", json={**body, "metadata": ORIGINAL})
        assert response.status_code == 409

    async def test_edit_requires_the_original_seen_by_the_editor(self):
        await self.insert()
        old, = (await self.client.get("/library")).json()["items"]
        buf = BytesIO()
        with Image.new("RGB", (80, 60), "green") as sample:
            sample.save(buf, "PNG")
        replaced = await self.client.put("/library/1/image", content=buf.getvalue(),
                                         headers={**RAW, "X-Previous-Digest": old["digest"]})
        assert replaced.status_code == 200
        body = {"previous": ORIGINAL, "metadata": CHANGE}
        assert (await self.client.put("/library/1", json=body)).status_code == 422
        stale = await self.client.put("/library/1", json={**body, "digest": old["digest"]})
        assert stale.status_code == 409
        current, = (await self.client.get("/library")).json()["items"]
        assert current["tag"] == ORIGINAL["tag"] and current["series"] == ORIGINAL["series"]
        fresh = await self.client.put("/library/1", json={**body, "digest": current["digest"]})
        assert fresh.status_code == 200 and fresh.json()["tag"] == ["艺术", "经典"]

    async def test_name_and_legacy_edits(self):
        await self.insert()
        async def save(previous, metadata):
            body = {"digest": self.digest, "previous": previous, "metadata": metadata}
            return await self.client.put("/library/1", json=body)

        for name in (" ", "蛙" * 41):
            assert (await save(ORIGINAL, {"name": name})).status_code == 422
        name = "蛙" * 40
        result = (await save(ORIGINAL, {"name": f" {name} "})).json()
        assert result["name"] == name and result["tag"] == ORIGINAL["tag"]
        assert (await save(ORIGINAL, {"name": "旧窗口"})).status_code == 409
        assert (await save(ORIGINAL, CHANGE)).json()["name"] == name
        previous = {**CHANGE, "name": name}
        assert (await save(previous, {"name": None})).json()["name"] is None

    async def test_reorder_existing_tags(self):
        await self.insert()
        new = {"tag": ["大笑", "经典"], "series": "黑板前"}
        body = {"digest": self.digest, "previous": ORIGINAL, "metadata": new}
        result = await self.client.put("/library/1", json=body)
        assert result.status_code == 200
        item, = (await self.client.get("/library")).json()["items"]
        assert item["tag"] == new["tag"]
        assert item["series"] == new["series"]
