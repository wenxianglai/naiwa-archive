"""Mixed archive over the same HTTP contract in both database modes."""
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock

from PIL import Image
from pydantic import ValidationError
import pytest
from sqlalchemy import event, update
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import ArchiveItem as Item
from app.schemas.archive import Meme, SearchQuery
from app.services.archive import Archive
from app.services.ingest import Metadata, ingest
from scripts import find_similar
from tests.auth_helpers import signup
from tests.gif_samples import gif_bytes
from tests.stores import store
from tests.test_find_similar import expected, library as library
from tests.test_ingest import sample
from tests.test_live_api import client

REVISIONS = {"X-Naiwa-Media-Revision": "1"}


class GifAPI(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.engine = self.enterContext(store(self.root))
        self.app = create_app(self.root, engine=self.engine)
        await self.enterAsyncContext(self.app.router.lifespan_context(self.app))
        self.api = await self.enterAsyncContext(client(self.app))
        self.media = [sample((200, 200), "RGB", "JPEG"), gif_bytes(), sample((200, 200)), gif_bytes(frames=1)]
        for i, raw in enumerate(self.media, 1):
            metadata = Metadata(name="跳舞" if i == 2 else "奶蛙跳舞", tag=["经典", "大笑"], series="测试")
            assert ingest(raw, metadata, self.root, self.engine).id == i

    async def test_media_properties_and_favorites(self):
        page = (await self.api.get("memes?sort=oldest")).json()
        assert [m["id"] for m in page["data"]] == [1, 2, 3, 4]
        static, animated, png, single = page["data"]
        facts = {"media_type", "animated", "frame_count", "duration_ms"}
        assert not facts.intersection(static) and static.keys() == png.keys()
        assert Meme.model_validate(static).media_type == "static"
        assert {k: animated[k] for k in facts} == dict(media_type="gif", animated=True, frame_count=2, duration_ms=160)
        assert {k: single[k] for k in facts} == dict(media_type="gif", animated=False, frame_count=1, duration_ms=80)
        errors: list[dict[str, object]] = [
            dict(animated=False), dict(duration_ms=None), dict(media_type="static"), dict(frame_count=301),
        ]
        for invalid in errors:
            with pytest.raises(ValidationError):
                Meme.model_validate({**animated, **invalid})
        assert (await self.api.get("memes/2")).json()["data"] == animated
        assert animated in (await self.api.get("memes/1/related")).json()["data"]
        await signup(self.api)
        assert (await self.api.put("memes/2/like")).status_code == 200
        assert (await self.api.get("me/likes")).json()["data"] == [{**animated, "likes": 1}]
        categories = (await self.api.get("categories")).json()
        assert [tag["covers"] for tag in categories["tags"]] == [[2], [4]]
        assert [tag["gif_ids"] for tag in categories["tags"]] == [[2], [4]]
        assert categories["series"] == [{"name": "测试", "count": 4, "covers": [2, 4, 3], "gif_ids": [2, 4]}]

    async def test_revision_opt_in_covers_all_read_paths_without_changing_old_pages(self):
        old = (await self.api.get("memes?limit=2")).json()
        assert all("media_revision" not in m for m in old["data"])
        first = (await self.api.get("memes?limit=2", headers=REVISIONS)).json()
        assert first["next_cursor"] == old["next_cursor"]
        result = (await self.api.get("memes", headers=REVISIONS)).json()
        versions = {m["id"]: m["media_revision"] for m in result["data"]}
        assert len(set(versions.values())) == 4
        for i, version in versions.items():
            assert len(version) == 32 and version not in sha256(self.media[i - 1]).hexdigest()
            assert (await self.api.get(f"memes/{i}", headers=REVISIONS)).json()["data"]["media_revision"] == version
        await signup(self.api)
        await self.api.put("memes/2/like")
        for path in ("me/likes", "memes/1/related", "memes?mode=text&q=跳舞", "memes?media_type=gif"):
            items = (await self.api.get(path, headers=REVISIONS)).json()["data"]
            assert items and all(m["media_revision"] == versions[m["id"]] for m in items)
        groups = (await self.api.get("categories", headers=REVISIONS)).json()
        for group in groups["series"] + groups["tags"]:
            assert group["cover_revisions"] == {str(i): versions[i] for i in group["covers"]}

    async def test_stale_revision_never_delivers_a_replacement_or_an_object_key(self):
        url = "memes/1/image"

        async def revision():
            return (await self.api.get("memes/1", headers=REVISIONS)).json()["data"]["media_revision"]

        old = await revision()
        assert (await self.api.get(url, params={"revision": old})).content == self.media[0]
        for token in ("", "wrong", "a" * 33, old + "&revision=" + old):
            assert (await self.api.get(url + "?revision=" + token)).status_code == 422
        # An unversioned legacy file can lose ownership without changing the logical ID.
        with self.engine.begin() as db:
            db.execute(update(Item).where(Item.id == 1).values(media_owner_id=3))
        moved = await revision()
        assert moved != old
        for change in (dict(media_version="a" * 32), dict(sha256="b" * 64)):
            with self.engine.begin() as db:
                db.execute(update(Item).where(Item.id == 1).values(**change))
            new = await revision()
            assert new not in (old, moved)
            moved = new
        for r2 in (False, True):
            self.app.state.r2 = r2
            for query in ("size=320", "size=640", "size=original", "download=true"):
                stale = await self.api.get(f"{url}?{query}&revision={old}")
                assert stale.status_code == 409 and stale.json()["error"]["code"] == "MEDIA_CHANGED"
                assert "x-naiwa-media" not in stale.headers and "no-store" in stale.headers["cache-control"]
                if r2:
                    current = await self.api.get(f"{url}?{query}&revision={moved}")
                    assert current.headers["x-naiwa-media"] == "archive/" + "b" * 64 + "/original.jpg"
        with self.engine.begin() as db:
            db.execute(update(Item).where(Item.id == 1).values(deleted_at=datetime.now(timezone.utc)))
        for r2 in (False, True):
            self.app.state.r2 = r2
            for size in ("original", "320"):
                assert (await self.api.get(f"{url}?size={size}&revision={old}")).status_code == 404

    async def test_filters_before_count_cursor_and_fallback(self):
        await signup(self.api)
        await self.api.put("memes/2/like")
        await self.api.put("memes/3/like")
        filters = {"media_type": "gif", "tag": "经典", "series": "测试", "sort": "likes", "limit": 1}
        first = (await self.api.get("memes", params=filters)).json()
        assert first["total"] == 2 and first["liked_ids"] == [2] and first["next_cursor"]
        cursor = first["next_cursor"]
        last = (await self.api.get("memes", params={**filters, "cursor": cursor})).json()
        assert last["total"] == 2 and last["liked_ids"] == [] and last["next_cursor"] is None
        assert last["data"][0]["id"] == 4
        for select in ("static", None):
            other = {**filters, "cursor": cursor}
            if select:
                other["media_type"] = select
            else:
                del other["media_type"]
            assert (await self.api.get("memes", params=other)).status_code == 422
        for value in ["webp", "all", "GIF", "", "gif&media_type=static"]:
            assert (await self.api.get("memes?media_type=" + value)).status_code == 422
        with self.engine.begin() as db:
            db.execute(update(Item).where(Item.id == 4).values(deleted_at=datetime.now(timezone.utc)))
        self.app.state.finder = Mock(return_value=[sha256(raw).hexdigest() for raw in self.media])
        for params in [dict(q="跳舞"), dict(ask="跳舞"), dict(mode="text", q="奶蛙跳舞"),
                       dict(mode="hybrid", q="奶蛙跳舞"), dict(mode="text", q="NW-2")]:
            resp = await self.api.get("memes", params={"media_type": "gif", **params})
            body = resp.json()
            assert body["total"] == 1 and body["data"][0]["id"] == 2, (params, body)
        self.app.state.finder.assert_not_called()
        statics = (await self.api.get("memes?media_type=static&sort=likes")).json()
        assert [m["id"] for m in statics["data"]] == [3, 1]
        assert statics["liked_ids"] == [3]

    async def test_file_delivery_and_visibility(self):
        url = "memes/2/image"
        for size in ("320", "640"):
            response = await self.api.get(url, params={"size": size})
            assert response.headers["content-type"] == "image/png"
            with Image.open(BytesIO(response.content)) as cover:
                assert cover.size == (200, 200) and cover.format == "PNG"
                assert getattr(cover, "n_frames", 1) == 1 and cover.getchannel("A").getpixel((0, 0)) == 0
            assert (await self.api.get(f"{url}?size={size}&v=7")).content == response.content
        for path in (url, url + "?size=original", url + "?size=original&v=7", url + "?download=true"):
            response = await self.api.get(path)
            assert response.content == self.media[1]
            assert response.headers["content-type"] == "image/gif"
            assert response.headers["content-disposition"].endswith('filename="naiwa-2.gif"')
            assert response.headers["content-disposition"].startswith("attachment" if "download" in path else "inline")
        cover_path = self.root / "320/2.png"
        cover_path.write_bytes(self.media[1])
        assert (await self.api.get(url + "?size=320")).status_code == 404
        cover_path.unlink()
        assert (await self.api.get(url + "?size=320")).status_code == 404
        for item_id, ext in [(1, "jpg"), (3, "png")]:
            response = await self.api.get(f"memes/{item_id}/image?size=320")
            assert response.content == self.media[item_id - 1]
            assert response.headers["content-disposition"].endswith(f'.{ext}"')
        self.app.state.r2 = True
        prefix = f"archive/{sha256(self.media[1]).hexdigest()}/"
        for query, name in [("", "original.gif"), ("?size=320", "320.png"), ("?size=640", "640.png"),
                            ("?size=320&v=7", "320.png"), ("?size=original&v=7", "original.gif"),
                            ("?download=true", "original.gif"), ("?size=640&download=true", "640.png")]:
            result = await self.api.get(url + query)
            assert result.headers["x-naiwa-media"] == prefix + name
        with self.engine.begin() as db:
            db.execute(update(Item).where(Item.id == 2).values(deleted_at=datetime.now(timezone.utc)))
        for mode in (False, True):
            self.app.state.r2 = mode
            for path in ("memes/2", url, url + "?size=320", url + "?size=320&v=7", url + "?download=true"):
                hidden = await self.api.get(path)
                assert hidden.status_code == 404 and "x-naiwa-media" not in hidden.headers

    async def test_mixed_pages_and_categories_use_one_query_each(self):
        await self._check_page_reads({})
        await self._check_page_reads(REVISIONS)

    async def _check_page_reads(self, headers):
        reads = []

        @event.listens_for(self.engine, "before_cursor_execute")
        def record(conn, cursor, statement, parameters, context, executemany):
            # Count search CTEs as well as plain SELECTs. PostgreSQL separately records rate limits.
            if statement.lstrip().upper().startswith(("SELECT", "WITH")) and "auth_throttles" not in statement:
                reads.append(statement)

        for path in ("memes", "memes?media_type=gif", "memes?media_type=static", "memes?q=跳舞&mode=text",
                     "categories"):
            reads.clear()
            response = await self.api.get(path, headers=headers)
            assert response.status_code == 200
            assert len(reads) == 1, path
            if path == "categories":
                continue
            records = response.json()["data"]
            gifs = {row["id"]: (row["animated"], row["frame_count"], row["duration_ms"]) for row in records
                    if row.get("media_type") == "gif"}
            assert gifs == ({} if "media_type=static" in path else {2: (True, 2, 160), 4: (False, 1, 80)})

    async def test_no_public_upload_and_no_gif_avatar(self):
        await signup(self.api)
        self.app.state.allow_custom_avatar = True
        for i in (1, 3):
            headers = {"Content-Type": "application/octet-stream"}
            response = await self.api.put("me/avatar", content=self.media[i], headers=headers)
            assert response.status_code == 422
            assert (await self.api.post("submissions", content=self.media[i], headers=headers)).status_code == 404

    async def test_vocabulary_fallback_uses_selected_media_and_suggestions_ignore_stale_model_hits(self):
        gif = gif_bytes(marker=55)
        item_id = ingest(gif, Metadata(tag=["开心", "抱抱亲亲"]), self.root, self.engine).id
        path = "memes?mode=text&media_type=gif&q=开心抱抱亲亲"
        before = (await self.api.get(path)).json()
        assert [row["id"] for row in before["data"]] == [item_id]
        # A statics-only longer first word must not change the GIF segmentation.
        ingest(sample((51, 52)), Metadata(tag=["开心抱抱", "亲亲"]), self.root, self.engine)
        assert (await self.api.get(path)).json() == before
        self.app.state.finder = Mock()
        self.app.state.finder.suggest.return_value = [("开心模型", [sha256(gif).hexdigest()])]
        assert (await self.api.get("suggestions?q=开心")).json()["data"] == ["开心抱抱"]


@pytest.mark.parametrize("frames", [1, 2])
def test_newest_gif_is_browsable_without_blocking_static_neighbors(library, tmp_path, frames):
    gif = ingest(gif_bytes(frames=frames), Metadata(), tmp_path, library.engine)
    assert gif.id == 6
    assert find_similar.main() == 0
    assert library.stored() == expected(1, 2, 3, 4, 5)
    assert len(library.model.looked_at) == 5
    with Session(library.engine) as db:
        archive = Archive(db, tmp_path, None)
        latest = archive.search(SearchQuery.model_validate({"limit": 1}))
        assert latest.data[0].media_type == "gif" and latest.data[0].id == gif.id
        assert latest.total == 6 and latest.next_cursor
        older = archive.search(SearchQuery.model_validate({"limit": 1, "cursor": latest.next_cursor}))
        assert older.data[0].media_type == "static" and older.data[0].id == 5
