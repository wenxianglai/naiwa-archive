"""Run v1 against isolated stores, including edits from another process."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, func, insert, select
from sqlalchemy.orm import Session

from admin.server import create_app as create_admin
from tests.stores import store
from tests.auth_helpers import signup
from app.main import create_app
from app.models import ArchiveItem, MemeTag, SimilarMeme, Tag, UserLike, UserSession
from app.schemas.archive import PageQuery, SearchQuery
from app.services.archive import Archive
from app.services.ingest import Metadata, ingest
from scripts.export_contract import DOCS
from scripts.import_images import run


def client(app, cookies=None):
    return AsyncClient(transport=ASGITransport(app=app), base_url="https://localhost/api/v1/", cookies=cookies)


class TestLiveAPI(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.engine = self.enterContext(store(self.root))
        self.app = create_app(self.root, engine=self.engine)
        lifespan = self.app.router.lifespan_context(self.app)
        await self.enterAsyncContext(lifespan)
        self.api = await self.enterAsyncContext(client(self.app))

    def add_image(self, name="1.jpg", tags=(), series=None):
        data = (DOCS / "mock/images" / name).read_bytes()
        result = ingest(data, Metadata(tag=list(tags), series=series), self.root, self.app.state.engine)
        assert result.status == "imported"
        return result.id

    def trace_reads(self) -> list[int]:
        counts: list[int] = []

        def record(conn, cursor, statement, parameters, context, executemany):
            if statement.startswith("SELECT"):
                counts.append(cursor.rowcount)

        event.listen(self.engine, "after_cursor_execute", record)
        self.addCleanup(event.remove, self.engine, "after_cursor_execute", record)
        return counts

    async def test_page_reads_are_bounded_and_ties_use_id(self):
        with self.engine.begin() as conn:
            conn.execute(insert(ArchiveItem), [
                dict(sha256=f"{i:064x}", extension="jpg", width=10, height=10, file_size=100)
                for i in range(100)
            ])
        counts = self.trace_reads()
        for sort in ("newest", "likes", "oldest"):
            params: dict[str, str | int] = {"sort": sort, "limit": 20}
            expected = list(range(1, 101)) if sort == "oldest" else list(range(100, 0, -1))
            for offset in (0, 20):
                counts.clear()
                page = (await self.api.get("memes", params=params)).json()
                assert [m["id"] for m in page["data"]] == expected[offset:offset + 20]
                assert page["total"] == 100 and page["next_cursor"]
                assert len(counts) == (2 if offset else 1)
                params["cursor"] = page["next_cursor"]
                if self.engine.dialect.name == "postgresql":
                    assert 0 < max(counts) <= 21

    async def test_pages_load_ordered_tags_and_series_without_extra_reads(self):
        self.add_image(tags=["大笑", "经典"], series="画廊")
        self.add_image("2.png")
        self.add_image("3.jpg", tags=["经典", "大笑"], series="画廊")
        counts = self.trace_reads()
        first = (await self.api.get("memes?limit=2")).json()
        assert [(m["id"], m["tag"], m["series"]) for m in first["data"]] == [
            (3, ["经典", "大笑"], "画廊"), (2, [], None),
        ]
        assert first["total"] == 3 and first["next_cursor"]
        assert len(counts) == 1

        counts.clear()
        last = (await self.api.get("memes", params={"limit": 2, "cursor": first["next_cursor"]})).json()
        assert [(m["id"], m["tag"], m["series"]) for m in last["data"]] == [(1, ["大笑", "经典"], "画廊")]
        assert last["total"] == 3 and last["next_cursor"] is None
        assert len(counts) == 2

    async def test_page_and_detail_load_only_current_members_likes_without_extra_reads(self):
        self.add_image(tags=["经典", "大笑"])
        self.add_image("2.png")
        self.add_image("3.jpg", tags=["大笑", "经典"])
        await signup(self.api)
        for item_id in (1, 3):
            assert (await self.api.put(f"memes/{item_id}/like")).status_code == 200
        async with client(self.app) as other:
            await signup(other)
            assert (await other.put("memes/2/like")).status_code == 200

        counts = self.trace_reads()
        with Session(self.engine) as db:
            member = Archive(db, self.root, user_id=1)
            query = SearchQuery.model_validate({"limit": 2})
            first = member.search(query)
            assert [item.id for item in first.data] == [3, 2]
            assert first.liked_ids == [3] and first.next_cursor
            assert len(counts) == 1
            counts.clear()
            last = member.search(SearchQuery.model_validate({"limit": 2, "cursor": first.next_cursor}))
            assert last.liked_ids == [1] and last.total == 3
            assert len(counts) == 2
            counts.clear()
            favorites = member.favorites(PageQuery.model_validate({}))
            assert favorites.liked_ids == [item.id for item in favorites.data] == [3, 1]
            assert len(counts) == 1
            assert Archive(db, self.root, user_id=2).search(query).liked_ids == [2]
            assert Archive(db, self.root, user_id=None).search(query).liked_ids == []
            for viewer, expected in ((1, [1]), (2, []), (None, [])):
                counts.clear()
                detail = Archive(db, self.root, user_id=viewer).detail(1)
                assert detail.liked_ids == expected and detail.data.likes == 1
                assert len(counts) == 1

    async def test_filtered_total_when_all_items_after_the_cursor_are_removed(self):
        self.add_image(tags=["经典", "大笑"])
        self.add_image("2.png", tags=["其他"])
        self.add_image("3.jpg", tags=["大笑", "经典"])
        counts = self.trace_reads()
        params = {"tag": "经典", "limit": "1"}
        first = (await self.api.get("memes", params=params)).json()
        assert first["total"] == 2 and first["data"][0]["id"] == 3
        assert len(counts) == 1
        with Session(self.engine) as db, db.begin():
            hidden = db.get(ArchiveItem, 1)
            assert hidden is not None
            hidden.deleted_at = hidden.created_at
        counts.clear()
        last = (await self.api.get("memes", params={**params, "cursor": first["next_cursor"]})).json()
        assert last == {"data": [], "total": 1, "next_cursor": None, "liked_ids": []}
        assert len(counts) == 2

    async def test_picture_lookup_loads_metadata_only_for_reads(self):
        self.add_image(tags=["经典", "大笑"], series="画廊")
        self.add_image("2.png", tags=["大笑", "经典"], series="画廊")
        counts = self.trace_reads()
        detail = (await self.api.get("memes/2")).json()
        assert detail["data"]["tag"] == ["大笑", "经典"]
        assert detail["data"]["series"] == "画廊"
        assert len(counts) == 1

        counts.clear()
        page = (await self.api.get("memes/2/related")).json()
        assert [m["id"] for m in page["data"]] == [1]
        assert len(counts) <= 3

        counts.clear()
        with Session(self.engine) as db, db.begin():
            item = Archive(db, self.root, user_id=None).get(2, lock=True)
            assert item.likes == 0
            assert len(counts) == 1
            item.merged_into_id = 1

        redirect = await self.api.get("memes/2/related?limit=3")
        assert redirect.status_code == 307
        assert redirect.headers["location"] == "/api/v1/memes/1/related?limit=3"
        assert (await self.api.get("memes/3")).status_code == 404

    async def test_cursor_must_still_match(self):
        self.add_image()
        self.add_image("2.png")
        await signup(self.api)
        for item_id in (1, 2):
            assert (await self.api.put(f"memes/{item_id}/like")).status_code == 200
        for path in ("me/likes", "memes"):
            first = (await self.api.get(path, params={"limit": 1})).json()
            assert first["data"][0]["id"] == 2
            if path == "me/likes":
                assert (await self.api.delete("memes/2/like")).status_code == 200
            else:
                with Session(self.engine) as db, db.begin():
                    item = db.get(ArchiveItem, 2)
                    assert item is not None
                    item.deleted_at = item.created_at
            response = await self.api.get(path, params={"cursor": first["next_cursor"]})
            assert response.status_code == 422 and response.json()["error"]["code"] == "INVALID_CURSOR"
        assert (await self.api.get("memes/2/image")).status_code == 404

    async def test_categories_choose_visible_covers_in_one_query(self):
        self.add_image("1.jpg", tags=["A", "B", "独照"], series="合照")
        self.add_image("2.png", tags=["A"], series="合照")
        self.add_image("3.jpg", tags=["A", "B"], series="合照")
        self.add_image("4.png", series="合照")
        self.add_image("5.jpg", series="独照")
        self.add_image("6.png", tags=["A", "下架"], series="合照")
        self.add_image("7.jpg", tags=["B", "合并"], series="合照")
        with Session(self.engine) as db, db.begin():
            popular = db.get(ArchiveItem, 1)
            hidden = db.get(ArchiveItem, 6)
            merged = db.get(ArchiveItem, 7)
            assert popular is not None and hidden is not None and merged is not None
            popular.likes = 1
            hidden.deleted_at = hidden.created_at
            merged.merged_into_id = 2

        counts = self.trace_reads()
        categories = (await self.api.get("categories")).json()
        assert len(counts) == 1
        assert categories["tags"] == [
            {"name": "A", "count": 3, "covers": [1]},
            {"name": "B", "count": 2, "covers": [3]},
            {"name": "独照", "count": 1, "covers": [1]},
        ]
        assert categories["series"] == [
            {"name": "合照", "count": 4, "covers": [1, 4, 3]},
            {"name": "独照", "count": 1, "covers": [5]},
        ]
        for path in ("tags", "series"):
            assert (await self.api.get(path)).json() == {
                "data": [{"name": row["name"], "count": row["count"]} for row in categories[path]]
            }

    async def test_all_forty_topics_can_choose_different_covers(self):
        with self.engine.begin() as conn:
            conn.execute(insert(ArchiveItem), [
                dict(sha256=f"{i:064x}", extension="jpg", width=10, height=10, file_size=100)
                for i in range(41)
            ])
            conn.execute(insert(Tag), [dict(name=f"话题{i:02}") for i in range(40)])
            conn.execute(insert(MemeTag), [
                dict(meme_id=item, tag_id=tag, position=tag - 1)
                for item in range(1, 42) for tag in range(1, 41)
            ])
        assert (await self.api.get("categories")).json()["tags"] == [
            {"name": f"话题{i:02}", "count": 41, "covers": [41 - i]} for i in range(40)
        ]

    async def test_public_image_uses_one_query_with_or_without_session(self):
        self.add_image(tags=["经典"], series="画廊")
        expected = (self.root / "320/1.jpg").read_bytes()
        counts = self.trace_reads()
        for signed_in in (False, True):
            if signed_in:
                await signup(self.api)
                assert (await self.api.get("me")).status_code == 200
            counts.clear()
            response = await self.api.get("memes/1/image?size=320")
            assert response.status_code == 200 and response.content == expected
            assert len(counts) == 1

    async def test_openapi_and_empty_collection(self):
        contract = json.loads((DOCS / "openapi.json").read_bytes())
        live = (await self.api.get("http://localhost/openapi.json")).json()
        # Only the human-readable mode description differs from the fixture.
        live["info"]["description"] = contract["info"]["description"]
        assert live == contract
        assert not self.api.cookies
        await signup(self.api)
        for path in ("memes", "me/likes"):
            assert (await self.api.get(path)).json() == {
                "data": [], "liked_ids": [], "total": 0, "next_cursor": None,
            }
        for path in ("tags", "series"):
            assert (await self.api.get(path)).json() == {"data": []}
        assert (await self.api.put("memes/1/like")).status_code == 404
        assert (await self.api.get("http://localhost/library")).status_code == 404

    async def test_admin_import_and_edit_are_immediately_visible(self):
        raw = (DOCS / "mock/images/2.png").read_bytes()
        before = {"name": "抱肚子", "tag": ["A_%", "模式"], "series": "系列A"}
        tags = ["经典", "大笑"]
        after = {"name": "开心蛙", "tag": tags, "series": None}
        folder = Path(self.enterContext(TemporaryDirectory()))
        admin = create_admin(self.root, engine=self.engine, inbox=folder / "inbox")
        async with admin.router.lifespan_context(admin), AsyncClient(
            transport=ASGITransport(app=admin), base_url="http://localhost",
            headers={"X-Naiwa-Admin": "1"},
        ) as manager:
            digest = sha256(raw).hexdigest()

            source = folder / "input"
            source.mkdir()
            (source / "2.png").write_bytes(raw)
            assert run(source, self.root, Metadata.model_validate(before), None, False,
                       engine=self.engine, inbox=folder / "inbox") == 0
            entry, = (await manager.get("/inbox")).json()["pictures"]
            assert entry["state"] == "waiting" and entry["draft"] == before
            path = f"/inbox/{digest}/accept"
            assert (await self.api.get("memes")).json()["total"] == 0
            response = await manager.post(path, json=before)
            assert response.json()["id"] == 1
            detail = await self.api.get("memes/1")
            stamp = detail.json()["data"]["created_at"]
            assert stamp.endswith("Z")
            common = {"id": 1, "width": 540, "height": 900, "created_at": stamp}
            assert detail.json()["data"] == {**common, "likes": 0, **before}
            assert (await self.api.get("memes?q=肚子")).json()["total"] == 1
            assert (await self.api.get("memes/1/image")).content == raw
            assert (await self.api.get("memes/1/image?size=320")).content == (self.root / "320/1.png").read_bytes()
            assert (await self.api.get("memes/1/image?size=640")).content == (self.root / "640/1.png").read_bytes()
            assert (await self.api.get("memes?q=a_%25")).json()["total"] == 1
            await signup(self.api)
            await self.api.put("memes/1/like")
            body = {"digest": sha256(raw).hexdigest(), "previous": before, "metadata": after}
            edit = await manager.put("/library/1", json=body)
            assert edit.status_code == 200
            assert edit.json()["created_at"] == stamp
        assert (await self.api.get("memes?q=%25")).json()["total"] == 0
        page = (await self.api.get("memes?tag=经典&tag=大笑")).json()
        assert page["data"] == [{**common, "likes": 1, **after}]
        assert (await self.api.get("memes?q=肚子")).json()["total"] == 0
        assert (await self.api.get("memes?q=开心&tag=经典")).json()["data"] == page["data"]
        assert (await self.api.get("me/likes")).json()["data"] == page["data"]
        assert page["liked_ids"] == [1]
        assert (await self.api.get("series")).json()["data"] == []
        assert {t["name"] for t in (await self.api.get("tags")).json()["data"]} == set(tags)

    async def test_likes_survive_restarts_and_concurrent_writes(self):
        self.add_image()
        self.add_image("2.png")
        url = "memes/1/like"
        await signup(self.api)
        first = await self.api.put(url)
        assert first.json()["data"] == {"id": 1, "likes": 1, "liked": True}
        token = self.api.cookies["naiwa_session"]
        second_app = create_app(self.root, engine=self.engine)
        async with second_app.router.lifespan_context(second_app), client(
            second_app, self.api.cookies
        ) as same, client(second_app) as other:
            assert (await same.get("me/likes")).json()["liked_ids"] == [1]
            await signup(other)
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
            owners = db.scalars(select(UserLike.user_id)).all()
            assert sorted(owners) == [1, 1, 2]
            assert token not in db.scalars(select(UserSession.token_hash)).all()

    async def test_more_writes_than_worker_slots(self):
        self.add_image()
        await signup(self.api)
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
        for path in ["memes/1/image", "memes/" + "9" * 30, "memes/" + "9" * 30 + "/image"]:
            response = await self.api.get(path)
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "NOT_FOUND"
        assert (await self.api.get("memes?q=" + "9" * 30)).json()["total"] == 0

    async def test_related_and_literal_filters(self):
        self.add_image(tags=["大笑", "经典"], series="画廊")
        self.add_image("2.png", tags=["大笑", "经典"])
        self.add_image("3.jpg", series="画廊")
        self.add_image("4.png", tags=["大笑"])
        response = await self.api.get("memes/1/related")
        assert [row["id"] for row in response.json()["data"]] == [3, 2, 4]
        first = (await self.api.get("memes/1/related?limit=1")).json()
        rest = (await self.api.get("memes/1/related", params={"cursor": first["next_cursor"]})).json()
        assert first["data"] + rest["data"] == response.json()["data"]
        assert first["total"] == rest["total"] == 3 and rest["next_cursor"] is None
        response = await self.api.get("memes", params={"series": "画廊", "tag": "经典"})
        assert response.json()["total"] == 1
        assert (await self.api.get("memes?q=%25")).json()["total"] == 0

    async def test_related_shows_the_most_similar_pictures(self):
        self.add_image(tags=["大笑"], series="画廊")
        self.add_image("2.png", tags=["大笑"], series="画廊")
        self.add_image("3.jpg")
        self.add_image("4.png")
        with Session(self.engine) as db, db.begin():
            db.add_all(SimilarMeme(meme_id=a, similar_id=b, position=n)
                       for a, b, n in [(1, 4, 0), (1, 2, 1), (1, 3, 2), (2, 4, 0)])

        async def related(item_id, **query):
            page = (await self.api.get(f"memes/{item_id}/related", params=query)).json()
            return [row["id"] for row in page["data"]], page["total"], page["next_cursor"]

        assert await related(1) == ([4, 2, 3], 3, None)
        ids, total, cursor = await related(1, limit=2)
        assert (ids, total) == ([4, 2], 3)
        assert await related(1, limit=2, cursor=cursor) == ([3], 3, None)
        assert await related(2) == ([4], 1, None)

        with Session(self.engine) as db, db.begin():
            removed = db.get(ArchiveItem, 4)
            assert removed is not None
            removed.deleted_at = func.now()
        assert await related(1) == ([2, 3], 2, None)
        stale = await self.api.get("memes/1/related", params={"cursor": cursor})
        assert stale.status_code == 422 and stale.json()["error"]["code"] == "INVALID_CURSOR"
        # 相似图片全部下架时，仍可按标签找到图片。
        assert await related(2) == ([1], 1, None)

    async def test_missing_schema_blocks_startup(self):
        from app.database import fixture_database
        empty = fixture_database(self.root / "empty")
        missing = create_app(self.root, engine=empty)
        with self.assertRaisesRegex(RuntimeError, "Migrate Database"):
            async with missing.router.lifespan_context(missing):
                pass
