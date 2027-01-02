"""用离线合成页面验证分享检查器能区分真实显示、预载和残留图片。"""
import argparse
import asyncio
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from playwright.async_api import Browser, async_playwright

from tools.share_audit.audit import (
    ORIGIN,
    PICTURE,
    ROOT,
    LocalSPA,
    driver_environment,
    launch,
    problems,
)

DETAIL = "/api/v1/memes/3"
ORIGINAL = DETAIL + "/image?size=original"
PREVIEW = DETAIL + "/image?size=640"
STATIC = "/images/naiwa-03.webp"
LOGO = "/images/logo.svg"
NAME = "海边双笑奶蛙"


async def check(browser: Browser, folder: Path, sample: str) -> None:
    removed = sample.startswith("404")
    request = f'fetch("{DETAIL}")'
    if removed:
        og = STATIC if sample == "404-og" else LOGO
        html = f"""<title>NW-000003</title><meta property="og:image" content="{og}">
            <div class="page-picture"><main><div class="picture-problem">
            <h1>没有找到这张图片</h1><img src="{LOGO}" alt="标志"></div></main></div>"""
        if sample == "404-body":
            # 只在 JS 执行后插入第二张图，不能靠原始 HTML 或第一张图片命中。
            html += f"""<script>
                const old = document.querySelector('main').appendChild(new Image())
                old.src = '{STATIC}'
            </script>"""
            request = f"old.decode().then(() => {request})"
    else:
        srcset = "" if sample == "original" else f'srcset="{PREVIEW} 1x"'
        hidden = f'<img hidden src="{ORIGINAL}">' if sample == "hidden" else ""
        html = f"""<title>{NAME}</title><link rel="preload" as="image" href="{ORIGINAL}">
            <main><h1>{NAME}</h1><p class="picture-code">NW-000003</p>
            <div class="picture-stage">{hidden}<img src="{ORIGINAL}" {srcset}></div></main>"""

    (folder / "index.html").write_text(
        f'<!doctype html><meta charset="utf-8">{html}<script>{request}</script>', encoding="utf-8",
    )

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == DETAIL:
            return httpx.Response(404 if removed else 200, json={})
        if request.url.path != DETAIL + "/image":
            raise ValueError("非预期请求")
        return httpx.Response(200, content=(folder / STATIC[1:]).read_bytes(), headers={"Content-Type": "image/webp"})

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as api,
        await browser.new_context(service_workers="block") as context,
    ):
        spa = LocalSPA(folder, api, 3)
        await context.route("**/*", spa.serve)
        await context.route_web_socket("**/*", lambda ws: ws.close())
        page = await context.new_page()
        row = await spa.visit(page, "removed" if removed else "public", PICTURE)
        errors = problems(row, {3: NAME})
        if sample in ("preview", "hidden"):
            selected = await page.locator(".picture-stage img:visible").evaluate("i => i.currentSrc")
            if selected != ORIGIN + PREVIEW or 200 not in row["api"].get(ORIGINAL, []):
                raise RuntimeError(f"{sample} 未同时复现原图预载成功与预览图显示")
            expected = ["picture"]
        elif sample == "404-body":
            expected = ["stale", "stale-image"]
        elif sample == "404-og":
            expected = ["stale", "stale-preview"]
        else:
            expected = []
        if sorted(errors) != sorted(expected):
            raise RuntimeError(f"{sample} 预期 {expected}，实际 {errors}")


async def run(folder: Path, chromium: str | None) -> None:
    (folder / "images").mkdir()
    for path in (STATIC, LOGO):
        source = ROOT / "frontend/public" / path[1:]
        if source.resolve() != source:
            raise ValueError("测试资源不能是符号链接")
        shutil.copyfile(source, folder / path[1:])
    async with async_playwright() as pw, await launch(pw, folder, chromium) as browser:
        for case in ("404-logo", "404-body", "404-og", "original", "preview", "hidden"):
            await check(browser, folder, case)
    print("分享页 4 个反例均已识别，2 个正常对照通过。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="") as tmp:
        directory = Path(tmp).resolve()
        with patch.dict(os.environ, driver_environment(directory, args.chromium), clear=True):
            asyncio.run(run(directory, args.chromium))
