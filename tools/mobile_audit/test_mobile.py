"""计数器回归。完整浏览器路径用 run --quick 单独验证。"""

import os
import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from playwright.sync_api import Error

from tools.mobile_audit import run
from tools.mobile_audit.network import THUMB, Request, Traffic
from tools.mobile_audit.run import summary


class CleanupTest(unittest.TestCase):
    def test_launch_failure_keeps_playwright_files_in_fixture(self) -> None:
        # 只启动 Playwright 驱动。使用不存在的程序，避免下载或启动浏览器。
        with TemporaryDirectory() as root:
            outer = {key: root for key in ("TMPDIR", "TMP", "TEMP")}
            missing = str(Path(root) / "missing-audit-browser")
            with (
                TemporaryDirectory(dir=root) as site,
                patch.dict(os.environ, outer),
                patch.object(run, "fixture", return_value=nullcontext((Path(site), 5173))),
                patch.object(sys, "argv", ["run", "--chromium", missing]),
            ):
                with self.assertRaisesRegex(Error, "missing-audit-browser"):
                    run.main()
                self.assertEqual(os.environ["TMPDIR"], root)
            self.assertEqual(list(Path(root).glob("playwright*")), [])


class MetricsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.traffic = Traffic(Mock(), "http://127.0.0.1:5184")
        self.traffic.requests.extend([
            Request("font", blocked=True), Request("guest", 401), Request("asset", 200, cached=True),
            Request("search", 200), Request("image", 200, size=31),
        ])

    def test_fault_and_cancel(self) -> None:
        for label, path in [("one", THUMB), ("two", "/api/v1/memes/50/image")]:
            event = {"requestId": label, "type": "Image", "request": {"url": self.traffic.origin + path}}
            self.traffic.start(event)
        self.traffic.fail({"requestId": "one", "blockedReason": "inspector"})
        self.traffic.chunk({"requestId": "two", "dataLength": 42, "encodedDataLength": 17})
        self.traffic.fail({"requestId": "two", "canceled": True})
        counts = self.traffic.summarize(warm=True, fault=True)
        self.assertEqual(counts, {"requests": 7, "bytes": 48, "hits": 1, "fonts": 1, "failed": 3, "canceled": 1})

    def test_no_font_request_is_distinct_from_unblocked_font(self) -> None:
        self.traffic.requests.pop(0)
        counts = self.traffic.summarize(warm=True, fault=False)
        self.assertEqual((counts["fonts"], counts["failed"]), (0, 1))
        for req in (Request("font", 200), Request("font", canceled=True)):
            with self.subTest(req=req), self.assertRaises(RuntimeError):
                self.traffic.requests.append(req)
                self.traffic.summarize(warm=True, fault=False)
            self.traffic.requests.pop()

    def test_complete_body_and_cache(self) -> None:
        for label, cached in [("cold", False), ("warm", True)]:
            self.traffic.start({"requestId": label, "type": "Image", "request": {"url": self.traffic.origin + THUMB}})
            self.traffic.response({"requestId": label, "response": {
                "status": 200, "fromDiskCache": cached, "headers": {"Content-Length": "101"},
            }})
            self.traffic.chunk({"requestId": label, "encodedDataLength": 27})
            self.traffic.finish({"requestId": label, "encodedDataLength": 0 if cached else 400})
        self.assertEqual(self.traffic.summarize(warm=True, fault=False)["bytes"], 132)

    def test_reject_wrong_cache_or_missing_fault(self) -> None:
        with self.assertRaises(RuntimeError):
            self.traffic.summarize(warm=False, fault=False)
        with self.assertRaises(RuntimeError):
            self.traffic.summarize(warm=True, fault=True)

    def test_reject_failure_or_other_origin(self) -> None:
        for item in (Request("image", 500), Request("unexpected", 200)):
            with self.subTest(item=item), self.assertRaises(RuntimeError):
                self.traffic.requests.append(item)
                self.traffic.summarize(warm=True, fault=False)
            self.traffic.requests.pop()

    def test_range(self) -> None:
        self.assertEqual(summary([{"ms": x} for x in [102, 10, 23]], "ms"), "23 [10–102]")


if __name__ == "__main__":
    unittest.main()
