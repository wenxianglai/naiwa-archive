"""本机手机探索页体验检查。需安装项目依赖和 Playwright Chromium。"""

import argparse
import os
import subprocess
import time
from importlib.metadata import version
from pathlib import Path
from statistics import median
from unittest.mock import patch

from playwright.sync_api import Browser, Page, TimeoutError, sync_playwright

from tools.demo_preview import run as demo

from .fixture import fixture
from .network import Traffic, block


def visit(page: Page, origin: str, scenario: str, warm: bool) -> dict:
    session = page.context.new_cdp_session(page)
    traffic = Traffic(session, origin)
    fault = scenario == "broken"
    block(session, origin, fault)
    if scenario == "limited":
        session.send("Network.emulateNetworkConditions", {
            "offline": False, "latency": 120, "downloadThroughput": 250000, "uploadThroughput": 125000,
        })
        session.send("Emulation.setCPUThrottlingRate", {"rate": 2})
    errors: list[str] = []
    page.on("pageerror", lambda _: errors.append("脚本出错"))
    page.add_init_script(path=Path(__file__).with_name("observe.js"))

    def wait(name: str) -> None:
        try:
            page.wait_for_function(f"window.mobileAudit?.{name} !== undefined")
        except TimeoutError:
            raise RuntimeError(f"{scenario} 等待 {name} 可见并解码超时") from None

    page.goto(origin + "/explore", wait_until="commit")
    wait("first")
    if fault:
        page.locator('[data-code="NW-000051"]').get_by_text("图片未加载").wait_for()
        block(session, origin, False)
    search = page.get_by_role("combobox", name="搜索奶蛙")
    search.fill("海边双笑")
    page.keyboard.press("Enter")
    wait("search")
    page.locator('[data-code="NW-000003"]').tap()
    page.get_by_role("link", name="详细").tap()
    wait("original")
    page.get_by_role("button", name="返回", exact=True).tap()
    wait("returned")
    if search.input_value() != "海边双笑" or not page.locator(".search-status").is_visible():
        raise RuntimeError("返回后搜索词丢失")
    page.get_by_role("button", name="清空搜索").tap()
    wait("recovered")

    deadline = time.monotonic() + 30
    while traffic.pending and time.monotonic() < deadline:
        page.wait_for_timeout(50)
    times = page.evaluate("window.mobileAudit")
    if errors:
        raise RuntimeError("页面脚本出错")
    if times["preview"]:
        raise RuntimeError("提交前已出现预览结果，不能计算提交后耗时")
    return {**times, **traffic.summarize(warm, fault)}


def pair(browser: Browser, origin: str, scenario: str, width: int) -> list[dict]:
    with browser.new_context(
        viewport={"width": width, "height": {375: 667, 390: 844, 430: 932}[width]},
        is_mobile=True, has_touch=True, device_scale_factor=2, locale="zh-CN", service_workers="block",
    ) as context:
        results = []
        for warm in (False, True):
            page = context.new_page()
            results.append(visit(page, origin, scenario, warm))
            page.close()
        return results


FIELDS = ("first", "search", "original", "requests", "bytes", "hits", "fonts", "failed", "canceled")


def summary(rows: list[dict], key: str) -> str:
    values = [row[key] for row in rows]
    return f"{median(values):.0f} [{min(values):.0f}–{max(values):.0f}]"


def report(browser: Browser, port: int, quick: bool) -> None:
    origin = f"http://127.0.0.1:{port}"
    sha = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=demo.ROOT, text=True).strip()
    print(f"{sha} · Vite production · Playwright {version('playwright')} · Chromium {browser.version} · DPR 2 触屏")
    if quick:
        for scenario in ("local", "broken"):
            pair(browser, origin, scenario, 390)
        print("390px 正常与单图失败路径均通过，冷、热各一次。")
        return

    print("限速采用 120 ms 延迟、2/1 Mbit/s 下行/上行、CPU 降速 2 倍。其余为本机原速。")
    print("390×844，每格为中位数 [最小–最大]。全程外部字体不可用，LCP / CLS 为 N/A。")
    print("失败计入匿名 401、外部字体 CSS 拦截和单图故障注入。字体拦截为 0 表示页面未发起该请求。")
    print("|场景|缓存|n|首图 ms|搜索 ms|原图 ms|请求|图片 B|静态命中|字体拦截|预期失败|取消|原卡返回及恢复|")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    for scenario, label in (("local", "本地"), ("limited", "限速"), ("broken", "单图失败")):
        pairs = [pair(browser, origin, scenario, 390) for _ in range(3)]
        for index, cache in enumerate(("冷", "热")):
            rows = [sample[index] for sample in pairs]
            cells = "|".join(summary(rows, key) for key in FIELDS)
            print(f"|{label}|{cache}|{len(rows)}|{cells}|全部通过|", flush=True)
    for width in (375, 430):
        pair(browser, origin, "broken", width)
        print(f"{width}px 单图失败、搜索、原图、返回与恢复均通过，冷、热各一次。")


def driver_environment(folder: Path, port: int, chromium: str | None) -> dict[str, str]:
    # 驱动在启动 Chromium 之前就创建 profile 和 artifacts，必须一起放在临时目录里。
    env = demo.environment(folder, port)
    if not chromium:
        # 仅让驱动定位 Playwright 已安装的浏览器。
        cache = ("HOME", "USERPROFILE", "XDG_CACHE_HOME", "LOCALAPPDATA", "PLAYWRIGHT_BROWSERS_PATH")
        env.update({key: os.environ[key] for key in cache if key in os.environ})
    return env


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="本机 Chromium 可执行文件，省略使用 Playwright 自带版本")
    parser.add_argument("--quick", action="store_true", help="只验证 390px 正常与单图失败路径，不统计计时")
    args = parser.parse_args()
    with (
        fixture() as (folder, port),
        patch.dict(os.environ, driver_environment(folder, port, args.chromium), clear=True),
        sync_playwright() as playwright,
        playwright.chromium.launch(
            executable_path=args.chromium,
            # 避免给 Chromium 自建的 Unix socket 路径再加一层长目录名。
            env={**demo.environment(folder, port), "HOME": str(folder), "TMPDIR": str(folder.parent)},
            args=["--no-proxy-server", "--disable-preconnect", "--disable-quic", "--disable-background-networking",
                  f"--host-resolver-rules=MAP 127.0.0.1:{port} 127.0.0.1, MAP * ~NOTFOUND"],
        ) as browser,
    ):
        report(browser, port, args.quick)


if __name__ == "__main__":
    main()
