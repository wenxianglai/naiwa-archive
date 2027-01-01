"""对构建后的探索页做桌面和触屏冒烟测试。"""

import pytest
from playwright.sync_api import expect, sync_playwright


def test_static_policy():
    # Vite 预览不读取 Cloudflare 的 _headers，直接用构建产物给 HTML 加上同一条策略。
    base = "http://127.0.0.1:5173"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        headers = page.request.get(base + "/_headers").text().splitlines()
        policy = next(line.split(": ", 1)[1] for line in headers if line.startswith("  Content-Security-Policy:"))
        page.add_init_script("""
            window.blocks = [];
            document.addEventListener('securitypolicyviolation', e => blocks.push(e.effectiveDirective));
        """)
        page.route("https://fonts.googleapis.com/**", lambda route: route.fulfill(content_type="text/css", body=""))

        def protect_page(route):
            if route.request.resource_type != "document":
                route.continue_()
                return
            response = route.fetch()
            route.fulfill(response=response, headers={**response.headers, "Content-Security-Policy": policy})

        def hold_preload(route):
            # 等外部脚本下载完才放行，此时解析器应该仍停在 head。
            response = route.fetch()
            page.evaluate("window.beforeRoot = !document.getElementById('root')")
            route.fulfill(response=response)

        page.route(base + "/**", protect_page)
        page.route(base + "/preload.js", hold_preload)
        try:
            page.goto(base + "/")
            video = page.locator(".tour video")
            expect(video).to_be_attached()
            assert page.evaluate("beforeRoot && scrollY === 0 && !document.documentElement.classList.contains('restore-scroll')")
            video.dispatch_event("error")
            page.wait_for_function("""() => {
                const v = document.querySelector('.tour video');
                return v.src.startsWith('blob:') && (v.readyState >= 1 || v.error);
            }""")
            assert not page.evaluate("blocks")
            # 部分 Chromium 构建没有 H.264 解码器。
            if video.evaluate("""v => v.canPlayType('video/mp4; codecs="avc1.42E01E"')"""):
                assert video.evaluate("v => v.videoWidth") > 0

            page.goto(base + "/ranking")
            expect(page.get_by_role("heading", name="排行榜")).to_be_visible()
            expect(page.get_by_role("button", name="查看剩下 1 名")).to_be_visible()
            page.evaluate("scrollTo(0, 320)")
            page.wait_for_function("scrollY === 320")
            page.reload()
            expect(page.get_by_role("heading", name="排行榜")).to_be_visible()
            page.wait_for_function("scrollY === 320")
            assert page.evaluate("beforeRoot && document.documentElement.classList.contains('restore-scroll')")
            page.goto(base + "/explore")
            page.go_back()
            expect(page.get_by_role("heading", name="排行榜")).to_be_visible()
            page.wait_for_function("scrollY === 320")
            assert not page.evaluate("blocks")
        finally:
            browser.close()


@pytest.mark.parametrize("engine,device,width", [
    ("chromium", None, 1366),
    ("firefox", None, 1366),
    ("webkit", None, 1366),
    ("chromium", None, 767),
    ("chromium", None, 768),
    ("chromium", "Pixel 5", None),
    ("webkit", "iPhone 13", None),
])
def test_explore(engine, device, width):
    with sync_playwright() as playwright:
        browser = getattr(playwright, engine).launch()
        options = playwright.devices[device] if device else {"viewport": {"width": width, "height": 900}}
        page = browser.new_page(**options)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            page.goto("http://127.0.0.1:5173/explore")
            gallery = page.get_by_role("region", name="奶蛙画廊")
            image = gallery.get_by_role("img").first
            expect(image).to_be_visible()
            image.evaluate("img => img.decode()")
            assert image.evaluate("img => img.naturalWidth") > 0
            if device:
                image.tap()
            else:
                image.click()
            expect(page.get_by_role("group", name="图片操作")).to_be_visible()
            content, viewport = page.evaluate(
                "[document.documentElement.scrollWidth, document.documentElement.clientWidth]"
            )
            assert content <= viewport
            if width == 767:
                page.get_by_role("link", name="详细").click()
                related = page.get_by_role("region", name="相似的奶蛙").get_by_role("link")
                expect(related).to_have_count(12)
                page.set_viewport_size({"width": 768, "height": 900})
                expect(related).to_have_count(15)
                page.set_viewport_size({"width": 767, "height": 900})
                expect(related).to_have_count(12)
            assert not errors, errors
        except Exception:
            page.screenshot(path=f"screenshots/{engine}-{device or width}.png")
            raise
        finally:
            browser.close()
