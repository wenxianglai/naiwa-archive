"""对构建后的首页和图库做桌面和触屏冒烟测试。"""

import re

import pytest
from playwright.sync_api import expect, sync_playwright


def versioned_image(size, item_id=r"[1-9]\d*"):
    return re.compile(rf"^/api/v1/memes/{item_id}/image\?size={size}&revision=[0-9a-f]{{32}}$")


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
    ("webkit", "iPhone 6", None),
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
            if device == "iPhone 6":
                expect(image).to_have_attribute("src", versioned_image(320))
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


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_phone_landing(engine, capsys):
    with sync_playwright() as p:
        browser = getattr(p, engine).launch()
        page = browser.new_page(**p.devices["iPhone 6"])
        if engine == "chromium":
            session = page.context.new_cdp_session(page)
            session.send("Emulation.setCPUThrottlingRate", {"rate": 6})
            session.send("Network.enable")
            session.send("Network.emulateNetworkConditions", {
                "offline": False, "latency": 150,
                "downloadThroughput": 200000, "uploadThroughput": 90000,
            })
        requests, errors = [], []
        page.on("request", lambda request: requests.append(request.url))
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            page.goto("http://127.0.0.1:5173/")
            expect(page.get_by_role("heading", name="奶蛙档案馆")).to_be_visible(timeout=15000)
            assert 0 < page.locator(".flyer").count() <= 14
            page.wait_for_function("""() => Array.from(document.querySelectorAll('.flyer, .ring img'))
                .every(img => img.complete && img.naturalWidth)""")
            with capsys.disabled():
                print(engine, "首页", page.evaluate("""() => {
                    const images = performance.getEntriesByType('resource').filter(e => e.name.includes('/images/'))
                    return {images: images.length, bytes: images.reduce((sum, e) => sum + e.transferSize, 0),
                            paints: performance.getEntriesByType('paint').map(e => Math.round(e.startTime))}
                }"""), flush=True)
            assert page.evaluate("scrollY") == 0
            page.get_by_role("link", name="往下看分类").tap()
            expect(page.locator(".page-landing")).to_have_attribute("data-current", "albums", timeout=15000)
            page.locator(".ring img").first.evaluate("img => img.decode()")
            assert not any("fonts.googleapis.com" in url for url in requests)
            assert all("ring-classic-" in url for url in requests if "/images/ring-" in url)
            page.get_by_role("button", name="抽象梗图", exact=True).tap()
            page.locator('.ring img[src*="ring-meme-"]').first.evaluate("img => img.decode()")
            assert not errors, errors
        except Exception:
            print("Page errors", errors)
            page.screenshot(path=f"screenshots/landing-{engine}.png")
            raise
        finally:
            browser.close()


def test_legacy_gallery():
    # 设备预设只模拟触屏和视口。另行移除 Safari 12 没有的 API，确保不启动主应用。
    with sync_playwright() as p:
        browser = p.webkit.launch()
        page = browser.new_page(**p.devices["iPhone 6"])
        page.add_init_script("""
            delete window.ResizeObserver;
            delete Element.prototype.getAnimations;
            delete Promise.allSettled;
        """)
        requests, errors = [], []
        page.on("request", lambda request: requests.append(request.url))
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            page.goto("http://127.0.0.1:5173/")
            images = page.locator("section img")
            expect(images).to_have_count(8)
            images.first.evaluate("img => img.decode()")
            expect(images.first).to_have_attribute("src", versioned_image(320))
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            first = images.first.get_attribute("src")
            page.get_by_text("下一页", exact=True).tap()
            expect(images).to_have_count(8)
            expect(images.first).not_to_have_attribute("src", first)
            page.get_by_role("searchbox").fill("向日葵")
            page.get_by_role("button", name="搜索").tap()
            expect(images).to_have_count(1)
            images.first.tap()
            expect(page.get_by_text("查看原图", exact=True)).to_have_attribute(
                "href", versioned_image("original", 9)
            )
            images.first.evaluate("img => img.decode()")
            page.get_by_role("link", name="分类", exact=True).tap()
            page.get_by_role("link", name="经典", exact=True).tap()
            expect(page.get_by_role("status")).to_contain_text("经典")
            images.first.evaluate("img => img.decode()")
            page.get_by_role("link", name="排行榜", exact=True).tap()
            expect(page.get_by_role("status")).to_contain_text("排行榜")
            expect(images).to_have_count(8)
            assert not any(".webp" in url or ".mp4" in url or "/assets/full-" in url for url in requests)
            assert not errors, errors
        finally:
            browser.close()


def test_legacy_picture_links():
    base = "http://127.0.0.1:5173"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.add_init_script("delete window.ResizeObserver")
        requests = []
        page.on("request", lambda request: requests.append(request.url))
        try:
            page.goto(base + "/explore")
            # 第 24 张没有名字，卡片上的编号也要能原样搜到。
            card = page.locator('a[href="/picture/NW-000024"]')
            expect(card).to_have_text("NW-000024")
            page.get_by_role("searchbox").fill(card.inner_text())
            page.get_by_role("button", name="搜索").click()
            expect(page.locator("section img")).to_have_count(1)
            card.click()
            expect(page.get_by_text("查看原图")).to_have_attribute("href", versioned_image("original", 24))

            # 经典共九张，搜索翻页时仍沿用文本查询。
            page.goto(base + "/explore?q=经典")
            expect(page.locator("section img")).to_have_count(8)
            page.get_by_text("下一页", exact=True).click()
            expect(page.locator("section img")).to_have_count(1)
            assert any("mode=text" in url and "cursor=" in url for url in requests)

            page.goto(base + "/explore")
            expect(page.locator("section img")).to_have_count(8)
            page.evaluate("location.hash = 'NW-000009'")
            expect(page).to_have_url(base + "/picture/NW-000009")
            expect(page.get_by_text("查看原图")).to_have_attribute("href", versioned_image("original", 9))
            page.go_back()
            expect(page).to_have_url(base + "/explore")
            expect(page.locator("section img")).to_have_count(8)

            page.goto(base + "/#NW-000009")
            expect(page).to_have_url(base + "/picture/NW-000009")
            expect(page.get_by_text("查看原图")).to_be_visible()

            requests.clear()
            for code in ("NW-0000009", "NW-000000", "NW-123"):
                page.goto(base + "/picture/" + code)
                expect(page.get_by_role("status")).to_have_text("找不到图片")
            assert not any("/api/v1/memes" in url for url in requests)
        finally:
            browser.close()


def test_ranking_without_array_at():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.add_init_script("delete Array.prototype.at")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            page.goto("http://127.0.0.1:5173/ranking")
            page.get_by_role("button", name="查看剩下 1 名").click()
            expect(page.get_by_role("img", name="第 24 名")).to_be_visible()
            assert not errors, errors
        finally:
            browser.close()
