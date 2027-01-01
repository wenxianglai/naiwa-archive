"""用合成页面独立回归 observe.js，所有请求在浏览器内应答。"""

import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple
from unittest.mock import patch
from urllib.parse import urljoin

from playwright.sync_api import Page, Route, sync_playwright

from tools.demo_preview import run as demo
from tools.mobile_audit.run import driver_environment

ORIGIN = "http://127.0.0.1:5184"
ORIGINAL = "/api/v1/memes/3/image?size=original"
THUMB = "/api/v1/memes/3/image?size=640"
SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32"/></svg>'


class Case(NamedTuple):
    metric: str
    selected: str
    style: str = ""
    covered: bool = False


def respond(route: Route) -> None:
    if route.request.resource_type == "document":
        route.fulfill(content_type="text/html", body="<body></body>")
    elif route.request.resource_type == "image":
        route.fulfill(content_type="image/svg+xml", body=SVG)
    else:
        route.abort()


def check(page: Page, case: Case) -> bool:
    metric, selected, style, covered = case
    page.goto(ORIGIN)
    src = ORIGINAL if metric == "original" else THUMB
    image = f'<img src="{src}" srcset="{selected} 1x" style="{style}">'
    if covered:
        image += f'<img src="{THUMB}" style="position:absolute;inset:0;width:100%;height:100%">'
    if metric == "original":
        html = ('<a href="/picture/NW-000003" onclick="event.preventDefault()">详情</a>'
                f'<div class="picture-stage" style="position:relative;padding:16px">{image}</div>')
    else:
        html = ('<div class="page-explore"><div class="gallery"><button class="card" data-code="NW-000003">'
                f'{image}</button></div></div>')
    page.evaluate("html => document.body.innerHTML = html", html)
    img = page.locator("img").first
    page.evaluate("Promise.all([...document.images].map(img => img.decode()))")
    actual = img.evaluate("img => img.currentSrc")
    if actual != urljoin(ORIGIN, selected):
        raise RuntimeError("浏览器未选中测试指定的候选图")
    page.add_script_tag(path=Path(__file__).with_name("observe.js"))
    if metric == "original":
        page.locator("a").click()
    # 先在错误图片已解码的情况下让观察器检查数帧，再恢复正确图片验证正向路径。
    img.evaluate("""async img => {
        for (let i = 0; i < 3; i++) {
            await new Promise(requestAnimationFrame);
            await img.decode();
        }
    }""")
    rejected = page.evaluate("name => !(name in window.mobileAudit)", metric)
    # 32×32 的图片有 16×16 留在视口内，仍应记时。
    img.evaluate("""img => {
        img.nextElementSibling?.remove();
        img.removeAttribute('srcset');
        img.style.cssText = 'position:fixed;left:-16px;top:-16px';
    }""")
    page.wait_for_function("name => name in window.mobileAudit", arg=metric)
    return rejected


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    args = parser.parse_args()
    cases = {
        "预览图冒充原图": Case("original", THUMB),
        "零面积原图": Case("original", ORIGINAL, "width:0;height:0"),
        "零宽度原图": Case("original", ORIGINAL, "width:0;height:32px"),
        "零高度原图": Case("original", ORIGINAL, "width:32px;height:0"),
        "空图带内边距": Case("original", ORIGINAL, "width:0;height:0;padding:10px"),
        "空图带边框": Case("original", ORIGINAL, "box-sizing:border-box;width:20px;padding:8px;border:2px solid"),
        "仅内边距可见": Case("original", ORIGINAL, "position:fixed;left:-40px;top:10px;padding-right:20px"),
        "同容器预览遮挡": Case("original", ORIGINAL, covered=True),
        "原图冒充缩略图": Case("first", ORIGINAL),
        "编号不符": Case("first", "/api/v1/memes/4/image?size=320"),
        "重复尺寸": Case("original", ORIGINAL + "&size=640"),
        "来源不符": Case("original", "http://127.0.0.1:5185" + ORIGINAL),
    }
    with (
        TemporaryDirectory() as tmp,
        patch.dict(os.environ, driver_environment(Path(tmp), 5184, args.chromium), clear=True),
        sync_playwright() as playwright,
        playwright.chromium.launch(
            executable_path=args.chromium,
            env={**demo.environment(Path(tmp), 5184), "HOME": tmp, "TMPDIR": str(Path(tmp).parent)},
            args=["--no-proxy-server", "--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND"],
        ) as browser,
        browser.new_context(service_workers="block") as context,
    ):
        context.route("**/*", respond)
        page = context.new_page()
        failures = [name for name, case in cases.items() if not check(page, case)]
        if failures:
            raise SystemExit("误记成功：" + "、".join(failures))
        print(f"{len(cases)} 个反例均未记时，恢复为部分可见的有效图片后全部通过。")


if __name__ == "__main__":
    main()
