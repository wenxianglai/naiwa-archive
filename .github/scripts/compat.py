"""对构建后的探索页做桌面和触屏冒烟测试。"""

import pytest
from playwright.sync_api import expect, sync_playwright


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
