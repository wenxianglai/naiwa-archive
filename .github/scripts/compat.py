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


def test_mobile_baseline(capsys):
    with sync_playwright() as p, capsys.disabled():
        browser = p.chromium.launch()
        for origin in ("http://127.0.0.1:5173", "https://naiwa-archive.com"):
            page = browser.new_page(**p.devices["iPhone 6"])
            session = page.context.new_cdp_session(page)
            session.send("Emulation.setCPUThrottlingRate", {"rate": 6})
            session.send("Network.enable")
            session.send("Network.emulateNetworkConditions", {
                "offline": False, "latency": 150, "downloadThroughput": 200000, "uploadThroughput": 90000,
            })
            page.set_default_timeout(20000)
            try:
                response = page.goto(origin + "/", wait_until="domcontentloaded")
                print(origin, response.status, flush=True)
                page.locator("h1").first.wait_for()
                for y in (0, 100):
                    page.evaluate("y => window.scrollTo({top:y,behavior:'instant'})", y)
                    page.wait_for_timeout(4000)
                    print(origin, y, page.evaluate("""() => {
                        const entries = performance.getEntriesByType('resource')
                        const images = entries.filter(e => e.name.includes('/images/'))
                        return {ttfb: Math.round(performance.getEntriesByType('navigation')[0].responseStart),
                          paints:performance.getEntriesByType('paint').map(e=>Math.round(e.startTime)),
                          flyers: document.querySelectorAll('.flyer').length,
                          images:images.length, bytes: images.reduce((n,e)=>n+e.transferSize,0),
                          fonts:entries.filter(e=>e.name.includes('fonts.')).length}
                    }"""), flush=True)
                if origin.startswith("https"):
                    for path in ("/api/v1/memes?limit=2", "/api/v1/memes?limit=2"):
                        print("list", page.evaluate("""async path => {
                            const t = performance.now()
                            const res = await fetch(path)
                            const data = await res.json()
                            const list = Math.round(performance.now()-t)
                            if (!data.data?.length) return [res.status,list]
                            const img = new Image()
                            img.src = '/api/v1/memes/'+data.data[0].id+'/image?size=320'
                            await img.decode()
                            return [res.status,list, Math.round(performance.now()-t)-list]
                        }""", path), flush=True)
            except Exception as err:
                print(origin, str(err).splitlines()[0], flush=True)
            finally:
                page.close()
        browser.close()
