import sqlite3
from unittest.mock import patch

import httpx

from admin.downloads import Search
from scripts import wallpapers
from tests.test_admin_downloads import PREVIEW
from tests.test_dashboard import _AdminCase


class TestPreviewSources(_AdminCase):
    async def preview(self, catalog="all", source="奶蛙"):
        return await self.admin.post(PREVIEW, json={"source": source, "catalog": catalog, "limit": 3})

    async def test_timeout_preserves_wallpapers_but_direct_requests_still_fail(self):
        with patch("admin.downloads.naiwahub.select", side_effect=httpx.ReadTimeout("offline")):
            wallpapers = (await self.preview("wallpapers")).json()
            response = await self.preview()
            assert response.status_code == 200
            result = response.json()
            assert result["total"] == wallpapers["total"] > 0
            assert [i["title"] for i in result["items"]] == [i["title"] for i in wallpapers["items"]]
            assert "奶蛙 Hub" in result["warnings"][0]
            assert (await self.preview("hub")).status_code == 502
            assert (await self.preview(source="https://naiwahub.com/zh/topics/laugh")).status_code == 502

    async def test_failed_source_does_not_leak_a_partial_page(self):
        def broken_index():
            yield next(iter(wallpapers.select(Search(query="奶蛙"))))
            raise ValueError("损坏的索引")

        with patch("admin.downloads.naiwahub.select", return_value=broken_index()):
            result = (await self.preview(source="无匹配的关键词")).json()
            assert result["items"] == [] and result["total"] == 0
            assert "奶蛙 Hub" in result["warnings"][0]

    async def test_empty_results_are_distinct_from_source_failures(self):
        with patch("admin.downloads.naiwahub.select", return_value=[]):
            result = (await self.preview(source="无匹配的关键词")).json()
            assert result["items"] == [] and not result.get("warnings")
            with patch("admin.downloads.crawl_store.candidates", side_effect=sqlite3.OperationalError()):
                partial = (await self.preview(source="无匹配的关键词")).json()
                assert partial["items"] == [] and "跨站采集" in partial["warnings"][0]
                assert (await self.preview("web")).status_code == 503
                with patch("admin.downloads.wallpapers.select", side_effect=OSError()), \
                        patch("admin.downloads.naiwahub.select", side_effect=httpx.ReadTimeout("offline")):
                    assert (await self.preview()).status_code == 502
