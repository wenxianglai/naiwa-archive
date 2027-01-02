"""Exercise main's no-React gallery using the built preload script and synthetic media."""
import pytest
from playwright.sync_api import expect

from gif_support import BASE, chromium as chromium, decoded, screenshot, visit as visit


def legacy(page):
    page.add_init_script("""
        delete window.ResizeObserver;
        delete URLSearchParams.prototype.size;
        const native = window.matchMedia.bind(window);
        window.matchMedia = query => {
            const result = native(query);
            result.addEventListener = undefined;
            return result;
        };
    """)


@pytest.mark.parametrize("visit", ["reduced"], indirect=True)
def test_lite_filters_and_reduced_motion(visit):
    page, archive, _ = visit
    legacy(page)
    page.goto(BASE + "/explore?q=色块&cursor=8")
    formats = page.get_by_role("navigation", name="图片格式")
    formats.get_by_text("GIF", exact=True).click()
    expect(page.locator(".grid strong")).to_have_count(8)
    assert "cursor" not in page.url
    image = decoded(page, ".grid img")
    assert image.get_attribute("src").endswith("size=320")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    screenshot(page, "lite-gif-list")
    page.get_by_text("下一页", exact=True).click()
    expect(page.locator('.grid a[href="/picture/NW-000017"]')).to_be_visible()
    assert any(q.get("q") == ["色块"] and q.get("cursor") == ["8"] and q.get("media_type") == ["gif"]
               for _, path, q in archive.calls if path.endswith("/memes"))
    page.get_by_role("button", name="搜索").click()
    expect(page.locator('.grid a[href="/picture/NW-000001"]')).to_be_visible()
    assert "media_type=gif" in page.url and "cursor" not in page.url
    assert not archive.originals()
    archive.phase = "detail"
    page.locator(".grid img").first.click()
    assert decoded(page, "section img").get_attribute("src").endswith("size=640")
    assert not archive.originals()
    archive.fail = True
    archive.phase = "manual"
    page.get_by_role("button", name="播放 GIF").click()
    archive.phase = "retry"
    page.get_by_role("button", name="GIF 加载失败，重试").click()
    assert decoded(page, "section img").get_attribute("src").endswith("size=original")
    assert len(archive.originals()) == 2
    page.get_by_role("button", name="停止播放").click()
    assert decoded(page, "section img").get_attribute("src").endswith("size=640")
    expect(page.get_by_text("保存原图")).to_have_attribute("href", "/api/v1/memes/1/image?size=original&download=true")
    archive.phase = "list"
    page.go_back()
    expect(formats.get_by_text("GIF", exact=True)).to_have_attribute("aria-current", "page")
    formats.get_by_text("静态图").click()
    expect(page.locator(".grid img")).to_have_count(8)
    expect(page.locator(".grid strong")).to_have_count(0)
    assert len(archive.originals()) == 2


def test_lite_detail_autoplays_and_respects_motion_change(visit):
    page, archive, _ = visit
    legacy(page)
    archive.phase = "detail"
    page.goto(BASE + "/picture/NW-000001")
    image = decoded(page, "section img")
    assert image.get_attribute("src").endswith("size=original")
    assert len(archive.originals()) == 1
    page.emulate_media(reduced_motion="reduce")
    expect(page.get_by_role("button", name="播放 GIF")).to_be_visible()
    assert decoded(page, "section img").get_attribute("src").endswith("size=640")
