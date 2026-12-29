import hashlib
import json
from io import BytesIO
from unittest.mock import patch

import httpx
from httpx import Client
from PIL import Image

from admin.downloads import Search
from scripts import wallpapers
from scripts.naiwahub import BASE, INDEX
from tests.test_dashboard import _AdminCase, _picture, _undo_body
from tests.test_download_images import asset, image_bytes

DOWNLOAD = "/inbox/download"
PREVIEW = DOWNLOAD + "/preview"


class TestDownloads(_AdminCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.raw = image_bytes()
        self.item = asset("first", self.raw, rights={"status": "unknown"})
        self.assets = [self.item]
        self.url = BASE + self.item["file"]
        self.routes = {self.url: httpx.Response(200, content=self.raw)}
        self.requests: list[tuple[str, float]] = []
        self.now = 0.0

        def handle(request):
            url = str(request.url)
            self.requests.append((url, self.now))
            if url == INDEX:
                return httpx.Response(200, json={"schemaVersion": 1, "assets": self.assets})
            return self.routes[url]

        def delay(seconds):
            self.now += seconds

        def client(**kwargs):
            return Client(transport=httpx.MockTransport(handle), **kwargs)

        clock = self.enterContext(patch("scripts.download_images.time"))
        clock.sleep.side_effect = delay
        clock.monotonic.side_effect = lambda: self.now
        self.enterContext(patch("admin.downloads.httpx.Client", client))

    async def preview(self, source="捧腹 大笑", limit=10):
        response = await self.admin.post(PREVIEW, json={"source": source, "limit": limit})
        assert response.status_code == 200, response.text
        return response.json()["items"]

    async def test_page_preview_then_save_and_review(self):
        page = "https://naiwahub.com/zh/topics/laugh"
        self.routes[page] = httpx.Response(200, text='<article data-meme-id="first"></article>')
        item, = await self.preview(page)
        assert item == {"title": "奶蛙大笑", "bytes": len(self.raw), "token": item["token"],
                        "width": 0, "height": 0, "related": False, "page": "https://naiwahub.com/zh/memes/meme-first"}
        assert not self.inbox.exists()
        assert self.requests == [(page, 0), (INDEX, 1)]
        result = await self.admin.post(DOWNLOAD, json={"token": item["token"]})
        digest = self.item["sha256"]
        assert self.requests[-1] == (self.url, 2)
        assert result.json() == {"state": "waiting", "digest": digest, "added": True,
                                 "undo_token": result.json()["undo_token"]}
        assert (self.inbox / f"{digest}.png").read_bytes() == self.raw
        source = json.loads((self.inbox / ".sources" / f"{digest}.json").read_text(encoding="utf-8"))
        assert source["title"] == "奶蛙大笑" and source["url"] == self.url
        assert source["page"].endswith("/memes/meme-first") and source["rights"] == self.item["rights"]
        assert source["sha256"] == digest and source["rightsUnknown"]
        assert not (await self.admin.get("/library")).json()["items"]
        picture, = (await self.admin.get("/inbox")).json()["pictures"]
        assert picture["source_title"] == "奶蛙大笑" and picture["state"] == "waiting"
        rejected = await self.admin.put(f"/inbox/{digest}", json={"reason": "不合适"})
        assert rejected.json()["source_title"] == "奶蛙大笑"
        assert await self.preview() == []

    async def test_skip_existing_and_repeated_images_before_limit_and_recheck_on_save(self):
        self.ingest_picture(2)
        self.assets = [asset("in-library", _picture(2)), self.item, asset("same", self.raw),
                       asset("last", _picture(3), title={"zh": "大笑第二张"})]
        assert [item["title"] for item in await self.preview()] == ["奶蛙大笑", "大笑第二张"]
        item, = await self.preview(limit=1)
        await self.admin.post("/inbox?name=local.png", content=self.raw,
                              headers={"Content-Type": "application/octet-stream"})
        result = await self.admin.post(DOWNLOAD, json={"token": item["token"]})
        assert result.json() == {"digest": self.item["sha256"], "added": False, "state": "waiting"}
        local, = (await self.admin.get("/inbox")).json()["pictures"]
        assert "source_title" not in local and local["name"] == "local.png"
        next_item, = await self.preview(limit=1)
        assert next_item["title"] == "大笑第二张"

    async def test_filters_and_static_only_even_on_detail(self):
        self.assets.extend([asset("moving", self.raw, frames=2), asset("gif", self.raw, "gif")])
        for source in ("心情=开心", "系列=奶蛙", "标签=经典表情", "https://naiwahub.com/memes/meme-first"):
            assert len(await self.preview(source)) == 1
        for source in ("心情=难过", "系列=其它", "标签=聊天", "https://naiwahub.com/zh/memes/meme-moving",
                       "https://naiwahub.com/zh/memes/meme-gif"):
            assert await self.preview(source) == []

    async def test_resolution_and_related_collections(self):
        self.assets = [
            asset("gh-nailong-memes-a", _picture(1), width=2048, height=2048),
            asset("ghn-nailongnaiwa-b", _picture(2), width=2000, height=1800, description={"zh": "其它"}),
            asset("other", _picture(3), width=4096, height=4096),
            asset("small", _picture(4), width=719, height=3000, title={"zh": "奶龙"}),
            asset("unknown", _picture(5), title={"zh": "奶龙"}),
            asset("wide", _picture(6), width=1920, height=720, title={"zh": "奶龙"}),
            asset("best", _picture(7), width=1000, height=1000, title={"zh": "奶龙"}),
        ]
        query = {"source": "奶龙 捧腹", "limit": 3, "min_short_edge": 720}
        result = await self.admin.post(PREVIEW, json=query)
        assert [row["width"] for row in result.json()["items"]] == [1000, 1920]
        result = await self.admin.post(PREVIEW, json={**query, "include_collections": True})
        assert [(row["width"], row["related"]) for row in result.json()["items"]] == [
            (1000, False), (1920, False), (2048, True)]
        assert (await self.preview("奶龙", limit=1))[0]["width"] == 1000

    async def test_incorrect_index_dimensions_never_saved(self):
        self.item.update(width=1080, height=1080)
        item, = await self.preview()
        response = await self.admin.post(DOWNLOAD, json={"token": item["token"]})
        assert response.status_code == 422 and not self.inbox.exists()
        assert "尺寸" in response.text

    async def test_wallpaper_catalog_paging_and_hub_isolation(self):
        query = {"source": "奶蛙", "limit": 3, "catalog": "wallpapers", "min_short_edge": 720}
        first = (await self.admin.post(PREVIEW, json=query)).json()
        second = (await self.admin.post(PREVIEW, json={**query, "offset": 3})).json()
        assert first["total"] == second["total"] > 100
        pages = {row["page"] for row in first["items"] + second["items"]}
        assert len(pages) == 6 and all(url.startswith("https://github.com/Nailong-Studio/") for url in pages)
        assert not self.requests
        query.update(catalog="all", min_short_edge=0)
        all_items = (await self.admin.post(PREVIEW, json=query)).json()
        assert all_items["total"] == len({x.asset["sha256"] for x in wallpapers.select(Search())}) + 1
        query.update(source="https://naiwahub.com/memes/meme-first")
        assert (await self.admin.post(PREVIEW, json=query)).json()["total"] == 1

    async def test_webp_conversion_and_original_dedup(self):
        raw = image_bytes("WEBP")
        original = asset("still", raw, "webp", width=15, height=20)
        self.assets = [original, asset("duplicate", raw, "webp"), self.item]
        self.routes[BASE + original["file"]] = httpx.Response(200, content=raw)
        first = (await self.admin.post(PREVIEW, json={"source": "奶蛙", "limit": 1})).json()
        assert first["total"] == 2
        second = (await self.admin.post(PREVIEW, json={"source": "奶蛙", "limit": 1, "offset": 1})).json()
        assert second["items"][0]["page"].endswith("meme-first")
        saved = await self.admin.post(DOWNLOAD, json={"token": first["items"][0]["token"]})
        digest = saved.json()["digest"]
        png = (self.inbox / f"{digest}.png").read_bytes()
        assert digest == hashlib.sha256(png).hexdigest()
        with Image.open(BytesIO(png)) as result, Image.open(BytesIO(raw)) as source:
            assert result.format == "PNG" and result.tobytes() == source.tobytes()
        record = json.loads((self.inbox / ".sources" / f"{digest}.json").read_text(encoding="utf-8"))
        assert record["original_sha256"] == original["sha256"] and record["sha256"] == digest
        assert len(await self.preview()) == 1
        await self.admin.post("/inbox/undo", json=_undo_body(saved.json()))
        assert len(await self.preview()) == 2

    async def test_disguised_animation_is_not_imported(self):
        buf = BytesIO()
        with Image.new("RGB", (10, 10), "red") as a, Image.new("RGB", (10, 10), "blue") as b:
            a.save(buf, "WEBP", save_all=True, append_images=[b], duration=100)
        raw = buf.getvalue()
        self.assets = [asset("fake", raw, "webp")]
        self.routes[BASE + self.assets[0]["file"]] = httpx.Response(200, content=raw)
        item, = await self.preview()
        result = await self.admin.post(DOWNLOAD, json={"token": item["token"]})
        assert result.status_code == 422 and not self.inbox.exists()

    async def test_invalid_input_never_fetches(self):
        for source in ("", "标签=", "https://example.org/a.html", "local.html", "C:\\local.html",
                       "http://naiwahub.com/zh", "https://naiwahub.com/zh/" + "a" * 2048):
            assert (await self.admin.post(PREVIEW, json={"source": source, "limit": 1})).status_code == 422
        for limit in (0, 101, True):
            assert (await self.admin.post(PREVIEW, json={"source": "奶蛙", "limit": limit})).status_code == 422
        assert (await self.admin.post(DOWNLOAD, json={"token": self.url})).status_code == 409
        assert not self.requests and not self.inbox.exists()

    async def test_old_previews_expire_and_undo_removes_only_own_files(self):
        self.assets = [asset(str(index), _picture(index)) for index in range(100)]
        first = await self.preview(limit=100)
        assert len(first) == 100
        for _ in range(5):
            latest = await self.preview(limit=100)
        expired = await self.admin.post(DOWNLOAD, json={"token": first[0]["token"]})
        assert expired.status_code == 409 and len(self.requests) == 6
        self.routes[BASE + self.assets[0]["file"]] = httpx.Response(200, content=_picture(0))
        saved = await self.admin.post(DOWNLOAD, json={"token": latest[0]["token"]})
        digest = self.assets[0]["sha256"]
        assert saved.json()["added"]
        assert (await self.admin.post("/inbox/undo", json=_undo_body(saved.json()))).json() == {"removed": [digest]}
        assert not (self.inbox / ".sources" / f"{digest}.json").exists()
        assert not (self.inbox / f"{digest}.png").exists()

    async def test_undo_keeps_preexisting_source(self):
        digest = self.item["sha256"]
        info = self.inbox / ".sources" / f"{digest}.json"
        info.parent.mkdir(parents=True)
        original = {"sha256": digest, "title": "原来的标题"}
        info.write_text(json.dumps(original), encoding="utf-8")
        item, = await self.preview()
        saved = (await self.admin.post(DOWNLOAD, json={"token": item["token"]})).json()
        assert saved["added"]
        assert (await self.admin.post("/inbox/undo", json=_undo_body(saved))).json()["removed"] == [digest]
        assert json.loads(info.read_text(encoding="utf-8")) == original

    async def test_reject_corrupt_downloads_redirects_and_failures(self):
        item, = await self.preview()
        for response in (httpx.Response(200, content=self.raw[::-1]), httpx.Response(200, content=self.raw[:-1]),
                         httpx.Response(302, headers={"Location": "https://example.org/file.png"}),
                         httpx.Response(302, headers={"Location": self.url.replace("https:", "http:")}),
                         httpx.Response(429)):
            self.routes[self.url] = response
            result = await self.admin.post(DOWNLOAD, json={"token": item["token"]})
            assert result.status_code >= 400 and isinstance(result.json()["detail"], str)
        raw = image_bytes("GIF")
        self.assets = [asset("first", raw)]
        self.routes[self.url] = httpx.Response(200, content=raw)
        item, = await self.preview()
        assert (await self.admin.post(DOWNLOAD, json={"token": item["token"]})).status_code == 422
        assert not self.inbox.exists()
