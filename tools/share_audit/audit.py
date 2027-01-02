"""离线比较分享地址的 HTML、执行脚本后的页面和下架时的同标签刷新。"""
import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urljoin, urlsplit

import httpx
from playwright.async_api import Browser, Page, Playwright, Route, async_playwright
from sqlalchemy.orm import Session

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from tools.demo_preview import run as demo

ORIGIN = "http://127.0.0.1:5173"  # 仅作内存路由标识，没有对这个端口发起连接
PICTURE = "/picture/NW-000003"
CASES = {
    "home": "/", "explore": "/explore", "legacy": "/#NW-000003",
    "invalid": "/picture/NW-000000", "missing": "/picture/NW-999999",
    "review": "/picture/NW-000004", "public": PICTURE, "removed": PICTURE,
}

# 原始 HTML 保留 src。运行脚本后还要看浏览器从 srcset 等候选中选出的 currentSrc。
SNAPSHOT = """async ([html, checkBody, checkOriginal]) => {
  const doc = html === null ? document : new DOMParser().parseFromString(html, 'text/html')
  const stage = Array.from(doc.querySelectorAll('.picture-stage img'))
  const visible = checkOriginal ? stage.filter(i => i.checkVisibility({visibilityProperty: true, opacityProperty: true})) : []
  const original = visible.length === 1 ? visible[0] : null
  if (original) await original.decode()
  const image = i => ({src: i.getAttribute('src'), currentSrc: i.currentSrc || null,
                       alt: i.alt, loaded: i.complete && i.naturalWidth > 0, decoded: i === original})
  const meta = name => doc.querySelector('meta[name="' + name + '"]')?.content ?? null
  return {
    title: doc.title, description: meta('description'), robots: meta('robots'),
    canonical: doc.querySelector('link[rel~="canonical"]')?.getAttribute('href') ?? null,
    og: Array.from(doc.querySelectorAll('meta[property^="og:"]'), m => [m.getAttribute('property'), m.content]),
    heading: doc.querySelector('main h1')?.textContent ?? null,
    firstImage: doc.querySelector('main img[src], body > img[src]')?.getAttribute('src') ?? null,
    picture: stage.map(image),
    bodyImages: checkBody ? Array.from(doc.querySelectorAll('body img:not(.picture-stage img)'), image) : []
  }
}"""


def static_file(dist: Path, path: str) -> Path | None:
    target = (dist / path.lstrip("/")).resolve()
    return target if target.is_relative_to(dist) and target.is_file() else None


def old_content(snapshot: dict, names: dict[int, str], item: int) -> list[str]:
    """主图区仍检查任意旧图，其他正文图片只匹配目标图，避免误报站点标志。"""
    paths = {f"/api/v1/memes/{item}/image", f"/images/naiwa-{item:02d}.webp"}

    def target(url: str | None, *, preview: bool = False) -> bool:
        path = urlsplit(urljoin(ORIGIN + "/picture/", url or "")).path
        if preview:
            # 分享卡片不能拿另一张图冒充缺失的编号，正文中允许其他图片。
            return re.fullmatch(r"/api/v1/memes/\d+/image|/images/naiwa-\d+\.webp", path) is not None
        return path in paths

    def mentions_name(value: str) -> bool:
        return any(name and name in value for name in names.values())

    found = []
    stage, body = snapshot["picture"], snapshot.get("bodyImages", [])
    text = [snapshot[key] or "" for key in ("title", "heading", "description")]
    text.extend(img.get("alt", "") for img in stage)
    name = names.get(item)
    if any(map(mentions_name, text)) or (name and any(name in img.get("alt", "") for img in body)):
        found.append("text")
    if any(mentions_name(value) or (key.startswith("og:image") and target(value, preview=True))
           for key, value in snapshot["og"]):
        found.append("og")
    if stage or target(snapshot["firstImage"]) or any(target(i.get("src")) or target(i.get("currentSrc")) for i in body):
        found.append("image-link")
    if any(i["loaded"] for i in stage) or any(
        i.get("loaded") and target(i.get("currentSrc") or i.get("src")) for i in body
    ):
        found.append("loaded-picture")
    return found


def problems(row: dict, names: dict[int, str]) -> list[str]:
    """不要求可选的 meta。分别验证服务端收到的路径、脚本跳转与 API 可见性。"""
    case, dom = row["case"], row["dom"]
    address = PICTURE if case == "warm-removed" else CASES[case]
    final = PICTURE if case == "legacy" else address
    request = urlsplit(address).path if row["visit"] == "direct" else final
    errors = []
    if row["request"] != request or row["status"] != 200 or row["url"] != final:
        errors.append("route")
    if case in ("home", "explore"):
        return errors

    item = int(final.split("NW-")[-1])
    detail = f"/api/v1/memes/{item}"
    expected = 200 if case in ("public", "legacy") else 404
    statuses = row["api"]
    if (item and not statuses.get(detail)) or any(
        code != expected for responses in statuses.values() for code in responses
    ):
        errors.append("api")
    if expected == 200:
        original = detail + "/image?size=original"
        if (dom["heading"] != names[item] or names[item] not in dom["title"]
                or not statuses.get(original) or not any(
                    img.get("decoded") and img["loaded"] and img["currentSrc"] == ORIGIN + original
                    for img in dom["picture"])):
            errors.append("picture")
    else:
        if dom["heading"] != "没有找到这张图片" or (not item and statuses):
            errors.append("missing")
        if old_content(row["raw"], names, item) or old_content(dom, names, item):
            errors.append("stale")
        if "before404" in row:
            before = old_content(row["before404"], names, item)
            row["oldBefore404"] = before
            if "loaded-picture" in before:
                errors.append("stale-image")
            if case != "warm-removed" and ("text" in before or "og" in before):
                errors.append("stale-preview")
    return errors


class LocalSPA:
    def __init__(self, dist: Path, api: httpx.AsyncClient, item: int | None):
        self.dist, self.api = dist, api
        self.detail = f"/api/v1/memes/{item}"
        self.hold, self.ready = asyncio.Event(), asyncio.Event()
        self.hold.set()
        self.statuses: dict[str, list[int]] = {}

    async def serve(self, route: Route) -> None:
        req = route.request
        if req.method != "GET" or not req.url.startswith(ORIGIN + "/"):
            await route.abort()
            return
        path = urlsplit(req.url).path
        if path.startswith("/api/v1/"):
            response = await self.api.get(req.url)
            if path in (self.detail, self.detail + "/image"):
                key = req.url.removeprefix(ORIGIN)
                self.statuses.setdefault(key, []).append(response.status_code)
            if path == self.detail and not self.hold.is_set():
                # 只延后真实响应的送达，前端按原有逻辑在 pagehide 存下记录。
                self.ready.set()
                await self.hold.wait()
            await route.fulfill(status=response.status_code, body=response.content,
                                content_type=response.headers.get("content-type"))
            return
        target = static_file(self.dist, path)
        if not target and req.resource_type == "document":
            target = self.dist / "index.html"
        if target:
            await route.fulfill(path=target)
        else:
            await route.fulfill(status=404)

    async def visit(self, page: Page, case: str, address: str | None = None) -> dict:
        async def snapshot(html: str | None = None) -> dict:
            check_body = case not in ("home", "explore", "public", "legacy")
            check_original = html is None and case in ("public", "legacy")
            return await page.evaluate(SNAPSHOT, [html, check_body, check_original])

        self.statuses.clear()
        if case in ("missing", "review", "removed", "warm-removed"):
            self.ready.clear()
            self.hold.clear()
        before = None
        try:
            response = await page.goto(ORIGIN + address) if address else await page.reload()
            if not response:
                raise RuntimeError("没有收到文档响应")
            if not self.hold.is_set():
                await asyncio.wait_for(self.ready.wait(), timeout=25)
                if any(code != 404 for code in self.statuses[self.detail]):
                    raise RuntimeError(f"{case} 详情没有返回 404")
                await page.locator(".page-picture main").wait_for(state="attached")
                await page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
                before = await snapshot()
        finally:
            self.hold.set()

        if case in ("home", "explore"):
            await page.locator(".page-landing" if case == "home" else ".page-explore .card").first.wait_for()
        elif case in ("public", "legacy"):
            await page.locator(".picture-code").wait_for()
            await page.locator(".picture-stage img:visible").first.wait_for()
        else:
            await page.locator(".picture-problem").wait_for()
        await page.wait_for_load_state("networkidle")
        result = {
            "case": case, "visit": "direct" if address else "reload", "request": urlsplit(response.url).path,
            "status": response.status, "url": page.url.removeprefix(ORIGIN), "api": dict(self.statuses),
            "raw": await snapshot(await response.text()), "dom": await snapshot(),
        }
        if before:
            result["before404"] = before
        return result


async def inspect_link(browser: Browser, dist: Path, api: httpx.AsyncClient, case: str,
                       remove: Callable[[int], None]) -> list[dict]:
    address = CASES[case]
    item = int(address.split("NW-")[-1]) if "NW-" in address else None
    spa = LocalSPA(dist, api, item)
    async with await browser.new_context(service_workers="block") as context:
        await context.route("**/*", spa.serve)
        await context.route_web_socket("**/*", lambda ws: ws.close())
        page = await context.new_page()
        rows = [await spa.visit(page, case, address)]
        if item is not None:
            rows.append(await spa.visit(page, case))
        if case == "public":
            remove(3)
            for _ in range(2):
                rows.append(await spa.visit(page, "warm-removed"))
        return rows


def driver_environment(folder: Path, chromium: str | None) -> dict[str, str]:
    env = demo.environment(folder, 5173)
    if not chromium:
        # 让 Playwright 的驱动定位已安装的浏览器。传给浏览器进程的 HOME 仍为临时目录。
        cache = ("HOME", "USERPROFILE", "XDG_CACHE_HOME", "LOCALAPPDATA", "PLAYWRIGHT_BROWSERS_PATH")
        env.update({key: os.environ[key] for key in cache if key in os.environ})
    return env


async def launch(pw: Playwright, folder: Path, chromium: str | None) -> Browser:
    # Chromium 在 TMPDIR 下再建临时目录。缩短 Linux 上 SingletonSocket 的路径。
    env: dict[str, str | float | bool] = {
        **demo.environment(folder, 5173), "HOME": str(folder), "TMPDIR": str(folder.parent),
    }
    return await pw.chromium.launch(executable_path=chromium, env=env, args=[
        "--host-resolver-rules=MAP * ~NOTFOUND", "--no-proxy-server", "--disable-preconnect", "--disable-quic",
    ])


async def audit(folder: Path, chromium: str | None) -> dict:
    frontend = folder / "frontend"
    dist = folder / "site/dist"
    if any(name in sys.modules for name in ("library", "app", "admin")):
        raise RuntimeError("请在隔离的 Python 进程里运行检查器")
    from library import ArchiveItem, create_demo_app

    app = create_demo_app()
    names = {row["id"]: row["name"] for row in json.loads((frontend / "demo/library.json").read_bytes())["pictures"]}

    def remove(item: int) -> None:
        with Session(app.state.engine) as db, db.begin():
            row = db.get_one(ArchiveItem, item)
            row.deleted_at = row.created_at
            row.review_pending = item == 4

    rows = []
    async with app.router.lifespan_context(app), async_playwright() as pw:
        engine = app.state.engine
        if engine.dialect.name != "sqlite" or not Path(engine.url.database).resolve().is_relative_to(folder):
            raise RuntimeError("只能使用本次启动的临时 SQLite 图库")
        remove(4)
        async with await launch(pw, folder, chromium) as browser:
            for case in CASES:
                transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
                async with httpx.AsyncClient(transport=transport, trust_env=False) as api:
                    rows.extend(await inspect_link(browser, dist, api, case, remove))
            for row in rows:
                row["errors"] = problems(row, names)
            return {
                "chromium": browser.version,
                "files": {path: bool(static_file(dist, path)) for path in ("/robots.txt", "/sitemap.xml")},
                "spa": rows,
            }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="本地 Chromium 可执行文件路径，默认使用 Playwright 的 Chromium")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="") as tmp:
        folder = Path(tmp).resolve()
        env = driver_environment(folder, args.chromium)
        paths = sorted({urlsplit(url).path for url in CASES.values()})
        with patch.dict(os.environ, env, clear=True), patch.object(tempfile, "tempdir", tmp), \
                patch.object(sys, "path", [str(folder / "frontend/demo"), *sys.path]):
            demo.stage(folder)
            worker = subprocess.check_output(["node", HERE / "build.mjs", folder / "site", *paths],
                                             cwd=ROOT / "frontend")
            report = asyncio.run(audit(folder, args.chromium))
            report["workerWithAssetStub"] = json.loads(worker)
            report["git"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
            print(json.dumps(report, ensure_ascii=False, indent=2))
            if any(row["errors"] for row in report["spa"]):
                raise SystemExit("分享地址异常，见各行 errors")


if __name__ == "__main__":
    main()
