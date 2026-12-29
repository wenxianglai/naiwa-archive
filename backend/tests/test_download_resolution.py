import hashlib
import os
from contextlib import closing
from io import BytesIO
from unittest.mock import Mock, patch

from PIL import Image

from app.services.ingest import Metadata, _store_approved as ingest
from scripts import crawl_store, crawl_web
from scripts.export_contract import DOCS
from scripts.naiwahub import Candidate
from tests.test_admin_downloads import DOWNLOAD, PREVIEW
from tests.test_crawl_web import add
from tests.test_dashboard import _AdminCase
from tests.test_download_images import asset


class TestResolution(_AdminCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.raw = (DOCS / "mock/images/1.jpg").read_bytes()
        self.inbox.mkdir()
        self.small = self.inbox / "奶蛙 1.png"
        with Image.open(BytesIO(self.raw)) as image:
            image.resize((225, 150)).save(self.small)
        self.before = self.small.read_bytes()
        self.existing = hashlib.sha256(self.before).hexdigest()
        self.digest = hashlib.sha256(self.raw).hexdigest()
        self.item = Candidate("https://example.org/1.jpg", "https://example.org/", "奶蛙",
                              asset("large", self.raw, "jpg"))
        self.enterContext(patch("scripts.naiwahub.select", return_value=[self.item]))
        self.fetch = self.enterContext(patch("scripts.download_images.Fetcher.get", return_value=self.raw))

    async def preview(self, catalog="hub"):
        result = await self.admin.post(PREVIEW, json={"catalog": catalog, "source": "奶蛙", "limit": 1})
        assert result.status_code == 200, result.text
        return result.json()["items"]

    async def choice(self, catalog="hub"):
        item, = await self.preview(catalog)
        token = item["token"]
        result = await self.admin.post(DOWNLOAD, json={"token": token})
        assert result.json() == {
            "state": "larger", "digest": self.digest, "width": 900, "height": 600, "added": False,
            "existing": {"digest": self.existing, "width": 225, "height": 150},
        }
        assert self.small.read_bytes() == self.before
        assert not list(self.inbox.glob("*.jpg"))
        return {"token": token, "existing": self.existing}

    async def test_keep_separately_and_deduplicate_exact_copy(self):
        request = await self.choice()
        result = await self.admin.post(DOWNLOAD, json={**request, "decision": "keep"})
        assert result.json()["added"] and result.json()["digest"] == self.digest
        assert self.small.read_bytes() == self.before
        assert (self.inbox / f"{self.digest}.jpg").read_bytes() == self.raw
        repeat = await self.admin.post(DOWNLOAD, json={"token": request["token"]})
        assert repeat.json() == {"state": "waiting", "added": False, "digest": self.digest}

    async def test_decision_requires_the_same_reference(self):
        request = await self.choice()
        missing = await self.admin.post(DOWNLOAD, json={"token": request["token"], "decision": "keep"})
        assert missing.status_code == 422
        bad = await self.admin.post(DOWNLOAD, json={**request, "decision": "skip", "existing": "0" * 64})
        assert bad.status_code == 409
        assert await self.preview()
        # 替换内容但保留大小和时间，模拟本地指纹缓存仍然命中的情况。
        original = self.small.stat()
        self.small.write_bytes(b"x" * len(self.before))
        os.utime(self.small, ns=(original.st_atime_ns, original.st_mtime_ns))
        changed = await self.admin.post(DOWNLOAD, json={**request, "decision": "keep"})
        assert changed.status_code == 409
        self.small.unlink()
        gone = await self.admin.post(DOWNLOAD, json={**request, "decision": "skip"})
        assert gone.status_code == 409
        assert not list(self.inbox.glob("*.jpg"))

    async def test_full_size_copy_arrived_before_confirmation(self):
        request = await self.choice()
        full = self.inbox / "第二份.png"
        with Image.open(BytesIO(self.raw)) as image:
            image.save(full)
        stale = await self.admin.post(DOWNLOAD, json={**request, "decision": "keep"})
        assert stale.status_code == 409
        duplicate = await self.admin.post(DOWNLOAD, json={"token": request["token"]})
        assert not duplicate.json()["added"]
        assert duplicate.json()["digest"] == hashlib.sha256(full.read_bytes()).hexdigest()

    async def test_skipped_webp_uses_source_digest_and_leaves_library_untouched(self):
        accepted = ingest(self.before, Metadata(), self.root, self.engine)
        self.small.unlink()
        buf = BytesIO()
        with Image.open(BytesIO(self.raw)) as image:
            image.save(buf, "WEBP", lossless=True)
        self.fetch.return_value = buf.getvalue()
        self.item.asset = asset("large", buf.getvalue(), "webp")
        item, = await self.preview()
        prompt = (await self.admin.post(DOWNLOAD, json={"token": item["token"]})).json()
        assert prompt["state"] == "larger" and prompt["existing"]["digest"] == self.existing
        assert prompt["digest"] != hashlib.sha256(buf.getvalue()).hexdigest()
        skip = await self.admin.post(DOWNLOAD, json={"token": item["token"], "existing": self.existing,
                                                     "decision": "skip"})
        assert skip.json()["state"] == "accepted" and skip.json()["meme"] == accepted.id
        assert not await self.preview()
        assert (self.root / "original" / f"{accepted.id}.png").read_bytes() == self.before

    async def test_recheck_legacy_duplicates_once_on_request(self):
        with closing(crawl_store.open_store(self.root / "crawl")) as db:
            with db:
                for i in (1, 2):
                    crawl_store.finish(db, add(db, i).url, "重复", self.existing)
            web = Mock(blocked=set())
            web.get.side_effect = [("", self.raw), ("", self.before)]
            crawl_web.collect(db, web, self.root, self.inbox, 2, 1, 100)
            web.get.assert_not_called()
            args = crawl_web.parse_args(["--retry-duplicates"])
            assert args.resume and args.retry_duplicates
            for _ in range(2):
                crawl_web.collect(db, web, self.root, self.inbox, 2, 1, 100, retry_duplicates=True)
            assert web.get.call_count == 2
            assert [r[0] for r in db.execute("SELECT status FROM links ORDER BY rowid")] == ["候选", "重复"]

    async def test_crawl_keeps_larger_candidate_and_skip_follows_original(self):
        with closing(crawl_store.open_store(self.root / "crawl")) as db:
            add(db, 1)
            web = Mock(blocked=set())
            web.get.return_value = ("", self.raw)
            crawl_web.collect(db, web, self.root, self.inbox, 1, 1, 100)
            assert db.execute("SELECT status FROM links").fetchone()[0] == "候选"
            with db:
                # 旧版曾把同一对图片自动记成重复。
                db.execute("INSERT INTO matches VALUES(?,?)", (self.digest, self.existing))
        request = await self.choice("web")
        assert await self.preview("web")
        result = await self.admin.post(DOWNLOAD, json={**request, "decision": "skip"})
        assert result.json() == {"state": "waiting", "added": False, "digest": self.existing}
        assert not await self.preview("web")
        assert not await self.preview()
        assert self.small.read_bytes() == self.before
        self.small.unlink()
        assert await self.preview("web")
        assert await self.preview()
