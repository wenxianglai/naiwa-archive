"""检查器自身的反例。产品的短暂旧标题不作为测试通过的前提。"""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx

from tools.share_audit.audit import (
    ORIGIN,
    PICTURE,
    LocalSPA,
    old_content,
    problems,
    static_file,
)

NAME = "合成旧标题"
DETAIL = "/api/v1/memes/3"
IMAGE = DETAIL + "/image?size=original"


def snapshot(**changes):
    return {
        "title": "奶蛙档案馆", "heading": None, "description": None, "og": [],
        "firstImage": None, "picture": [], **changes,
    }


def unavailable():
    return {
        "case": "removed", "visit": "direct", "request": PICTURE, "url": PICTURE, "status": 200,
        "raw": snapshot(), "dom": snapshot(heading="没有找到这张图片"), "api": {DETAIL: [404], IMAGE: [404]},
    }


class ShareTests(unittest.TestCase):
    def test_hash_only_on_first_navigation_and_correct_original(self):
        row = {
            **unavailable(), "case": "legacy", "request": "/", "api": {DETAIL: [200], IMAGE: [200]},
            "dom": snapshot(title=NAME, heading=NAME, picture=[
                {"src": IMAGE, "currentSrc": ORIGIN + IMAGE, "loaded": True, "decoded": True},
            ]),
        }
        self.assertEqual(problems(row, {3: NAME}), [])
        self.assertIn("route", problems({**row, "url": "/#NW-000003"}, {3: NAME}))
        self.assertIn("route", problems({**row, "visit": "reload"}, {3: NAME}))
        row.update(visit="reload", request=PICTURE)
        self.assertEqual(problems(row, {3: NAME}), [])
        # 原图预载 200，src 未变，srcset 可以让浏览器实际解码另一张图。
        preview = IMAGE.replace("original", "640")
        row["api"][preview] = [200]
        row["dom"]["picture"].append({"src": IMAGE, "currentSrc": ORIGIN + IMAGE, "loaded": True, "decoded": False})
        for selected in (ORIGIN + preview, ORIGIN + IMAGE.replace("/3/", "/4/"),
                         ORIGIN + "/wrong" + IMAGE, "https://example.invalid" + IMAGE, ""):
            with self.subTest(currentSrc=selected):
                row["dom"]["picture"][0]["currentSrc"] = selected
                self.assertIn("picture", problems(row, {3: NAME}))

    def test_target_in_static_og_and_body_after_a_logo(self):
        logo = {"src": "/images/logo.svg", "alt": "站点标志", "loaded": True}
        dom = snapshot(heading="没有找到这张图片", firstImage=logo["src"], bodyImages=[logo],
                       og=[["og:image", logo["src"]]])
        row = {**unavailable(), "dom": dom}
        self.assertEqual(problems(row, {3: NAME}), [])
        for layer in ("raw", "dom"):
            for leak in (
                {"og": [["og:image", ORIGIN + "/images/naiwa-03.webp?v=1"]]},
                {"og": [["og:image", "../images/naiwa-03.webp"]]},
                {"bodyImages": [logo, {"src": "/images/naiwa-03.webp", "loaded": True}]},
                {"bodyImages": [logo, {**logo, "currentSrc": ORIGIN + IMAGE}]},
                {"bodyImages": [logo, {**logo, "alt": NAME}]},
            ):
                with self.subTest(layer=layer, leak=leak):
                    bad = {**row, layer: {**row[layer], **leak}}
                    self.assertIn("stale", problems(bad, {3: NAME}))

    def test_missing_number_still_rejects_another_known_title_or_stage_image(self):
        path = "/picture/NW-999999"
        row = {**unavailable(), "case": "missing", "request": path, "url": path,
               "api": {"/api/v1/memes/999999": [404]}}
        for leak in (
            {"title": NAME}, {"picture": [{"src": IMAGE, "loaded": True}]},
            {"og": [["og:image", DETAIL + "/image?size=640"]]},
            {"og": [["og:image", "/images/naiwa-03.webp"]]},
        ):
            bad = {**row, "dom": {**row["dom"], **leak}}
            self.assertEqual(problems(bad, {3: NAME}), ["stale"])

    def test_missing_optional_metadata_is_ok_but_stale_content_is_not(self):
        row = unavailable()
        self.assertEqual(problems(row, {3: NAME}), [])
        for layer in ("dom", "raw"):
            for change in ({"title": NAME}, {"og": [["og:image", IMAGE]]}, {"firstImage": IMAGE}):
                bad = {**row, layer: {**row[layer], **change}}
                self.assertIn("stale", problems(bad, {3: NAME}))
        self.assertIn("api", problems({**row, "api": {DETAIL: [503]}}, {3: NAME}))

    def test_before_404_separates_reference_from_loaded_image(self):
        before = snapshot(title=NAME, picture=[{"src": IMAGE, "loaded": False}])
        row = {**unavailable(), "case": "warm-removed", "visit": "reload", "before404": before}
        self.assertEqual(old_content(before, {3: NAME}, 3), ["text", "image-link"])
        self.assertEqual(problems(row, {3: NAME}), [])
        fresh = {**row, "case": "removed", "visit": "direct"}
        self.assertIn("stale-preview", problems(fresh, {3: NAME}))
        before["picture"][0]["loaded"] = True
        self.assertIn("stale-image", problems(row, {3: NAME}))

    def test_no_static_escape_or_spa_as_sitemap(self):
        with TemporaryDirectory() as tmp:
            dist = Path(tmp).resolve() / "dist"
            dist.mkdir()
            (dist / "index.html").write_text("spa")
            (dist.parent / "other").write_text("marker")
            self.assertEqual(static_file(dist, "/index.html"), dist / "index.html")
            self.assertIsNone(static_file(dist, "/sitemap.xml"))
            self.assertIsNone(static_file(dist, "/../other"))


class OfflineTests(unittest.IsolatedAsyncioTestCase):
    async def test_first_200_cannot_hide_behind_later_404_and_images_need_not_be_requested(self):
        row = {**unavailable(), "api": {DETAIL: [404]}}
        self.assertEqual(problems(row, {3: NAME}), [])
        for endpoint in (DETAIL, IMAGE):
            api = AsyncMock(spec=httpx.AsyncClient)
            api.get.side_effect = [httpx.Response(200), httpx.Response(404)]
            spa = LocalSPA(Path("."), api, 3)
            for _ in range(2):
                await spa.serve(AsyncMock(request=SimpleNamespace(url=ORIGIN + endpoint, method="GET")))
            self.assertEqual(spa.statuses[endpoint], [200, 404])
            bad = {**row, "api": {**row["api"], **spa.statuses}}
            self.assertIn("api", problems(bad, {3: NAME}))

    async def test_rejects_external_requests_other_loopback_ports_and_writes(self):
        api = AsyncMock(spec=httpx.AsyncClient)
        spa = LocalSPA(Path("."), api, 3)
        for url, method in [
            ("https://example.invalid/font", "GET"), (ORIGIN + "@example.invalid/", "GET"),
            ("http://127.0.0.1:5174/", "GET"), (ORIGIN + DETAIL, "PUT"),
        ]:
            route = AsyncMock(request=SimpleNamespace(url=url, method=method))
            await spa.serve(route)
            route.abort.assert_awaited_once()
        api.get.assert_not_called()
