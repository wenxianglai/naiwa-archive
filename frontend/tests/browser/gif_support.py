"""本地合成图片。先构建网站与后台，再运行 python -m pytest tests/browser/gif_support.py。

GIF_UI_PROOF 指定可选的截图和网络记录目录，CHROMIUM 指定可选的本机浏览器。
Playwright 拦截页面请求。Chromium 的下载另走 localhost，仅提供合成原图。
"""
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import monotonic
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, urlsplit

from PIL import Image
from playwright.sync_api import expect, sync_playwright
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT.parent / "backend/tests"))
from gif_samples import gif_bytes

PORT = int(os.getenv("GIF_UI_PORT", "5361"))
BASE = f"http://127.0.0.1:{PORT}"
PROOF = Path(os.environ["GIF_UI_PROOF"]) if os.getenv("GIF_UI_PROOF") else None
GIF = gif_bytes()
SINGLE = gif_bytes(frames=1)
REC = {"width": 200, "height": 200, "tag": ["色块"], "series": "示例", "created_at": "2026-02-03T12:00:00Z"}
PROFILE = {"id": 1, "username": "测试", "display_name": "测试#1", "avatar_id": None}


def still_image():
    with Image.open(BytesIO(GIF)) as image:
        image.load()
        cover, jpeg = BytesIO(), BytesIO()
        image.convert("RGBA").save(cover, "PNG")
        image.convert("RGB").save(jpeg, "JPEG")
        return cover.getvalue(), jpeg.getvalue()


COVER, JPEG = still_image()


def record(i):
    row = dict(REC, id=i, name=f"色块 {i}", likes=110 - i)
    if i % 2:
        animated = i != 101
        row.update(media_type="gif", animated=animated, frame_count=2 if animated else 1,
                   duration_ms=160 if animated else 80)
    return row  # 偶数模拟无媒体字段的旧 JPG 记录。


def page_of(records, query):
    start = int(query.get("cursor", ["0"])[0])
    limit = int(query.get("limit", ["40"])[0])
    rows = records[start:start + limit]
    end = start + len(rows)
    return dict(data=rows, liked_ids=[1, 2, 3], total=len(records),
                next_cursor=str(end) if end < len(records) else None)


def screenshot(page, name):
    if PROOF:
        page.screenshot(path=PROOF / f"{name}.png")


@pytest.fixture(scope="module")
def chromium():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        yield browser
        browser.close()


class MockArchive:
    def __init__(self):
        self.phase = "list"
        self.images = []
        self.calls = []
        self.fail = False
        self.fail_cover = False
        self.replaced = None
        self.entries = []
        self.errors = []
        self.accepted = []
        self.uploaded = []
        self.neighbors = {"pairs": {}, "total": 50, "matched": 50}

    def row(self, i):
        if self.replaced == i:
            return dict(record(2 if i % 2 else 1), id=i, name=f"色块 {i}", likes=110 - i)
        return record(i)

    def originals(self):
        return [row for row in self.images if row["kind"] == "original"]

    def image(self, route, gif, preview, download=False, single=False):
        animated = SINGLE if single else GIF
        kind = "cover" if preview else "download" if download else "original"
        body = (COVER if preview else animated) if gif else JPEG
        mime = ("image/png" if preview else "image/gif") if gif else "image/jpeg"
        headers = {"Cache-Control": "no-store"}
        if download:
            headers["Content-Disposition"] = 'attachment; filename="NW-000001.gif"'
        if gif:
            with Image.open(BytesIO(body)) as image:
                image.load()
                if preview:
                    assert image.format == "PNG" and image.n_frames == 1 and image.size == (200, 200)
                result = dict(phase=self.phase, url=route.request.url.removeprefix(BASE), kind=kind,
                              mime=mime, frames=image.n_frames, size=image.size, bytes=len(body))
            self.images.append(result)
            if not preview:
                result["sha256"] = sha256(body).hexdigest()
            if (not preview and self.fail) or (preview and self.fail_cover and route.request.url.endswith("size=640")):
                self.fail = False
                result.clear()
                result.update(phase=self.phase, url=route.request.url.removeprefix(BASE), kind=kind, status=503, bytes=0)
                return route.fulfill(status=503, headers=headers)
        return route.fulfill(content_type=mime, headers=headers, body=body)

    def handle(self, route):
        req = route.request
        url = urlsplit(req.url)
        if not req.url.startswith(BASE + "/"):
            return route.abort()
        path, q = url.path, parse_qs(url.query)
        if path.startswith("/api/v1/") or path.startswith("/admin/") and path != "/admin/" and not path.startswith("/admin/assets/"):
            self.calls.append((req.method, path, q))
        else:
            root, rel = (ROOT.parent / "backend/admin/dist", path[6:]) if path.startswith("/admin/") else (ROOT / "dist", path)
            asset = rel.lstrip("/") if rel == "/preload.js" or rel.startswith(("/assets/", "/images/")) else "index.html"
            assert ".." not in asset
            return route.fulfill(path=root / asset)

        def send(data):
            route.fulfill(json=data)

        if path == "/api/v1/me":
            return send({"data": PROFILE})
        if path == "/api/v1/categories":
            facet = {"name": "色块", "count": 101, "covers": [1, 2, 3], "gif_ids": [1, 3]}
            return send({"tags": [facet], "series": [dict(facet, name="示例")]})
        if path == "/api/v1/suggestions":
            return send({"data": []})
        if path == "/api/v1/explore-neighbors":
            return send(self.neighbors)
        if path == "/api/v1/memes":
            wanted = q.get("media_type", [None])[0]
            rows = [self.row(i) for i in range(1, 102)]
            return send(page_of([r for r in rows if not wanted or r.get("media_type", "static") == wanted], q))
        if path == "/api/v1/me/likes":
            return send(page_of([self.row(i) for i in (1, 2, 3)], q))
        m = re.fullmatch(r"/api/v1/memes/(\d+)(/image|/related)?", path)
        if m:
            i = int(m[1])
            if m[2] == "/image":
                return self.image(route, self.row(i).get("media_type") == "gif", q.get("size") in (["320"], ["640"]),
                                  q.get("download") == ["true"], i == 101)
            if m[2] == "/related":
                return send(page_of([self.row(n) for n in range(1, 20) if n != i], q))
            return send({"data": self.row(i), "liked_ids": [1, 2, 3]})
        if path.startswith("/admin/"):
            return self.admin(route, path[7:], q, send)
        self.errors.append(req.url)
        return route.fulfill(status=404)

    def admin(self, route, path, q, send):
        req = route.request
        if path == "status":
            return send({"waiting": len(self.entries), "temporary": False, "cloud": False})
        if path == "vocabulary":
            return send({"tag": [], "series": []})
        if path == "library":
            return send({"items": [dict(record(i), digest=str(i) * 64, deleted=False, bytes=100) for i in (1, 2)], "trash": []})
        if path == "inbox" and req.method == "GET":
            return send({"folder": "test", "pictures": self.entries, "allow_local_analysis": True})
        if path == "inbox/restore-jobs" and req.method == "GET":
            return send({"state": "idle"})
        if path == "model-review":
            return send({"connected": True, "operator": True, "jobs": {}, "results": {}})
        if path in ("inspect", "inbox") and req.method == "POST":
            body = req.post_data_buffer
            digest = sha256(body).hexdigest()
            if body not in (GIF, SINGLE, JPEG):
                return route.fulfill(status=422, json={"detail": "GIF 尾帧损坏"})
            if path == "inspect":
                return send(dict(digest=digest))
            name = q["name"][0]
            self.uploaded.append((name, body))
            self.add(name, body)
            return send(dict(added=True, digest=digest, state="waiting"))
        m = re.fullmatch(r"(inbox|library)/(\w+)/(image|analyze|accept)", path)
        if m:
            digest = m[2]
            if m[1] == "library":
                return self.image(route, digest == "1", q.get("size") in (["320"], ["640"]))
            entry = next(e for e in self.entries if e["digest"] == digest)
            if m[3] == "image":
                return self.image(route, entry["media_type"] == "gif", q.get("thumbnail") in (["1"], ["true"]))
            if m[3] == "analyze" and entry["media_type"] == "static":
                return send({"status": "ready"})
            if m[3] == "accept":
                self.accepted.append((digest, req.post_data_json))
                entry.update(state="accepted", meme=1)
                return send({"status": "imported", "id": 1})
        self.errors.append(req.url)
        return route.fulfill(status=404)

    def add(self, name, raw):
        self.entries.append(dict(name=name, digest=sha256(raw).hexdigest(), bytes=len(raw), width=200, height=200,
                                 state="waiting", reason=None, similar=None, twin=None, title=None, meme=None,
                                 media_type="gif" if raw != JPEG else "static", animated=raw == GIF))


@pytest.fixture
def visit(chromium, request):
    mode = getattr(request, "param", "desktop")
    phone = mode != "desktop"
    context = chromium.new_context(
        viewport={"width": 390, "height": 844} if phone else {"width": 1280, "height": 860},
        is_mobile=phone, has_touch=phone, reduced_motion="reduce" if mode == "reduced" else "no-preference",
        service_workers="block",
    )
    archive = MockArchive()
    context.route("**/*", archive.handle)
    page = context.new_page()
    page.on("pageerror", lambda error: archive.errors.append(str(error)))
    page.set_default_timeout(15000)
    expect.set_options(timeout=12000)
    if PROOF:
        PROOF.mkdir(parents=True, exist_ok=True)
    # Chromium 的原生下载可能绕过 context.route，专用本地端口只应答这个合成文件。
    class Download(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/api/v1/memes/1/image?size=original&download=true":
                self.send_error(404)
                return
            archive.images.append(dict(phase=archive.phase, url=self.path, kind="download", mime="image/gif",
                                       sha256=sha256(GIF).hexdigest(), bytes=len(GIF)))
            self.send_response(200)
            self.send_header("Content-Type", "image/gif")
            self.send_header("Content-Disposition", 'attachment; filename="NW-000001.gif"')
            self.send_header("Content-Length", str(len(GIF)))
            self.end_headers()
            self.wfile.write(GIF)

    with ThreadingHTTPServer(("127.0.0.1", PORT), Download) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield page, archive, mode
        server.shutdown()
        thread.join()
    if PROOF:
        (PROOF / f"{request.node.name}.json").write_text(json.dumps(archive.images, ensure_ascii=False, indent=2))
    context.close()
    assert not archive.errors, archive.errors
    assert not [row for row in archive.originals() if row["phase"] == "list"]


def decoded(page, selector):
    image = page.locator(selector).first
    expect(image).to_be_visible()
    image.evaluate("img => img.decode()")
    assert image.evaluate("img => img.naturalWidth") == 200
    return image


def corner_alpha(image):
    return image.evaluate("""img => {
        const ctx = document.createElement('canvas').getContext('2d');
        ctx.drawImage(img, 0, 0);
        return ctx.getImageData(0, 0, 1, 1).data[3];
    }""")


def test_newest_gif_does_not_wait_for_static_progress(visit):
    page, archive, _ = visit
    archive.neighbors = {"pairs": {}, "total": 50, "matched": 0, "ready_ids": []}
    page.goto(BASE + "/explore")
    first = '[data-code="NW-000001"]'
    second = '[data-code="NW-000002"]'
    assert corner_alpha(decoded(page, first + " img")) == 0
    expect(page.locator(second)).to_have_count(0)
    archive.neighbors = {"pairs": {}, "total": 50, "matched": 50}
    assert corner_alpha(decoded(page, second + " img")) == 255
    expect(page.locator(first + " .gif-badge")).to_be_visible()
    calls = [path for _, path, _ in archive.calls if path == "/api/v1/explore-neighbors"]
    assert len(calls) >= 2 and not archive.originals()
    archive.calls.clear()
    page.goto(BASE + "/explore?media_type=gif")
    expect(page.locator(".gallery .gif-badge")).to_have_count(40)
    assert not any(path == "/api/v1/explore-neighbors" for _, path, _ in archive.calls)


@pytest.mark.parametrize("visit", ["desktop", "mobile", "reduced"], indirect=True)
def test_flow(visit):
    page, archive, mode = visit
    with page.expect_response(BASE + "/preload.js") as preload:
        page.goto(BASE + "/explore?q=色块")
    assert preload.value.body() == (ROOT / "dist/preload.js").read_bytes()
    group = page.get_by_role("group", name="图片格式")
    group.get_by_text("GIF", exact=True).click()
    first = page.locator('[data-code="NW-000001"]')
    expect(page.locator(".gallery .gif-badge")).to_have_count(40)
    image = decoded(page, ".gallery img")
    assert image.get_attribute("src").endswith("size=640" if mode == "desktop" else "size=320")
    screenshot(page, mode + "-list")
    page.evaluate("scrollTo(0, document.body.scrollHeight)")
    expect(page.locator(".gallery .gif-badge")).to_have_count(51)
    assert any(q.get("q") == ["色块"] and q.get("media_type") == ["gif"] and q.get("cursor") == ["40"]
               for _, path, q in archive.calls if path == "/api/v1/memes")
    page.wait_for_timeout(450)
    page.evaluate("scrollTo(0, 0)")
    assert archive.images and not archive.originals()
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    first.click()
    archive.phase = "detail"
    page.locator(".action-open").click()
    toggle = page.locator(".gif-toggle")
    expect(toggle).to_be_visible()
    if mode == "reduced":
        expect(toggle).to_have_text("播放 GIF")
        decoded(page, ".picture-stage img:visible")
        screenshot(page, mode + "-cover")
        assert not archive.originals()
        archive.phase = "manual"
        toggle.click()
    playing = '.picture-stage img[src*="size=original"]:visible'
    original = decoded(page, playing).element_handle()
    screenshot(page, mode + "-playing")
    # 读取 Chromium 实际绘制的两帧，合成样本的色块在绿和橙之间交替。
    # 忙时截图耗时可能接近 160 ms 的整轮时长，错开采样时刻。
    colors = set()
    deadline = monotonic() + 5
    for delay in (0, 50, 90, 140, 20, 100, 30, 80) * 3:
        page.wait_for_timeout(delay)
        with Image.open(BytesIO(page.locator(playing).screenshot())) as frame:
            red, green, *_ = frame.getpixel((frame.width * 3 // 8, frame.height * 3 // 8))
            colors.add(red > green)
        if len(colors) == 2 or monotonic() >= deadline:
            break
    assert len(colors) == 2
    assert len(archive.originals()) == 1
    expect(page.locator(".picture-send")).to_have_text("复制封面")
    toggle.click()
    expect(toggle).to_have_text("播放 GIF")
    assert original.evaluate("img => !img.isConnected && !img.hasAttribute('src')")
    archive.phase = "retry"
    archive.fail = True
    toggle.click()
    expect(toggle).to_contain_text("重试")
    toggle.click()
    decoded(page, playing)
    archive.phase = "save"
    with page.expect_download() as saved:
        page.locator(".picture-download").click()
    assert saved.value.suggested_filename.endswith(".gif")
    assert saved.value.path().read_bytes() == GIF
    archive.phase = "switch"
    before = page.locator(playing).element_handle()
    page.locator('.picture-related .card[href$="000003"]').click()
    expect(page).to_have_url(BASE + "/picture/NW-000003")
    if mode == "reduced":
        expect(toggle).to_have_text("播放 GIF")
        assert not any(row["phase"] == "switch" for row in archive.originals())
        archive.phase = "manual-switch"
        toggle.click()
    decoded(page, playing)
    assert before.evaluate("img => !img.isConnected && !img.hasAttribute('src')")
    page.locator(".picture-back").click()
    expect(page).to_have_url(BASE + "/picture/NW-000001")
    # doublePress.ts 会拦截半秒内点在同一位置的新按钮。
    page.wait_for_timeout(550)
    page.locator(".picture-back").click()
    expect(group.get_by_text("GIF", exact=True)).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".gallery .gif-badge")).to_have_count(51)
    archive.phase = "reenter"
    first.click()
    page.locator(".action-open").click()
    if mode == "reduced":
        expect(toggle).to_have_text("播放 GIF")
        assert not any(row["phase"] == "reenter" for row in archive.originals())
    else:
        decoded(page, playing)
        page.emulate_media(reduced_motion="reduce")
        expect(toggle).to_have_text("播放 GIF")
    expect(page.locator(playing)).to_have_count(0)


def test_other_lists_and_direct_link(visit):
    page, archive, _ = visit
    for path, selector in (("categories", ".collection-cover"), ("ranking", ".podium-image"), ("profile", ".gallery")):
        page.goto(BASE + "/" + path)
        expect(page.locator(selector + " .gif-badge").first).to_be_visible()
        decoded(page, selector + " img")
        page.evaluate("scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(240)
        assert not archive.originals()
    page.emulate_media(reduced_motion="reduce")
    archive.phase = "detail"
    page.goto(BASE + "/picture/NW-000101")
    expect(page.locator(".gif-toggle")).to_have_text("查看 GIF 原图")
    assert not archive.originals()
    archive.phase = "manual"
    page.locator(".gif-toggle").click()
    decoded(page, '.picture-stage img[src*="size=original"]:visible')
    assert archive.originals()[0]["frames"] == 1
    page.goto(BASE + "/picture/NW-000002")
    decoded(page, '.picture-stage img[src*="size=original"]:visible')
    expect(page.locator(".picture-send")).to_have_text("复制图片")
    expect(page.locator(".gif-toggle")).to_have_count(0)


def test_admin_manual_review(visit):
    page, archive, _ = visit
    archive.add("测试.gif", GIF)
    archive.add("静态.jpg", JPEG)
    archive.add("单帧.gif", SINGLE)
    page.goto(BASE + "/admin/#/review")
    toggle = page.locator(".gif-toggle")
    expect(toggle).to_have_text("播放 GIF")
    expect(page.locator("#queue .gif-badge")).to_have_count(2)
    expect(page.locator("#start-restore")).to_contain_text("1 张")
    expect(page.locator("#picture-name")).to_have_value("测试")
    expect(page.locator("#labels")).to_be_visible()
    page.wait_for_timeout(400)
    assert not archive.originals() and archive.images
    toggle.scroll_into_view_if_needed()
    screenshot(page, "admin-review")
    archive.phase = "manual"
    toggle.click()
    original = decoded(page, '#picture img[src$="/image"]:visible').element_handle()
    assert len(archive.originals()) == 1
    expect(page.locator("#picture img:visible")).to_have_count(1)
    page.locator("#picture-name").fill("人工审核")
    page.locator("#accept").click()
    expect(page.locator("#fact-name")).to_have_text("静态.jpg")
    assert original.evaluate("img => !img.isConnected && !img.hasAttribute('src')")
    assert archive.accepted == [(sha256(GIF).hexdigest(), {"name": "人工审核", "tag": [], "series": None})]
    archive.phase = "list"
    page.goto(BASE + "/admin/#/models")
    expect(page.get_by_text("GIF 仅人工审核", exact=True)).to_be_visible()
    expect(page.get_by_role("checkbox")).to_have_count(1)
    page.goto(BASE + "/admin/#/review/batch")
    page.get_by_label("图片格式").select_option("gif")
    expect(page.locator(".batch-tile")).to_have_count(1)
    page.get_by_role("button", name="全选", exact=True).click()
    page.get_by_role("button", name="批量通过", exact=True).click()
    expect(page.locator(".batch-preview")).to_contain_text("GIF")
    page.get_by_role("button", name="确认通过", exact=True).click()
    expect(page.locator(".batch-tile")).to_have_count(0)
    assert archive.accepted[-1][0] == sha256(SINGLE).hexdigest()
    assert len(archive.originals()) == 1
    assert not any(path.endswith("/analyze") and sha256(GIF).hexdigest() in path
                   for _, path, _ in archive.calls)


def test_review_corrected_extension(visit):
    page, archive, _ = visit
    archive.add("错误.jpg", GIF)
    digest = sha256(GIF).hexdigest()
    preview = BASE + f"/admin/inbox/{digest}/image?thumbnail=true"
    page.route(preview, lambda route: route.fulfill(status=422))
    page.goto(BASE + "/admin/#/review")
    expect(page.locator("#fact-name")).to_have_text("错误.jpg")
    page.wait_for_function("""() => ['#queue img', '#picture img'].every(selector => {
        const image = document.querySelector(selector);
        return image?.complete && !image.naturalWidth;
    })""")
    page.unroute(preview)
    # 送审后后台为同一摘要选用正确文件，审核台不刷新页面。
    archive.entries.clear()
    with page.expect_file_chooser() as choose:
        page.get_by_role("button", name="选图片", exact=True).first.click()
    choose.value.set_files({"name": "正确.gif", "mimeType": "image/gif", "buffer": GIF})
    expect(page.locator("#fact-name")).to_have_text("正确.gif")
    decoded(page, "#picture img")
    decoded(page, "#queue img")
    expect(page.locator("#picture-name")).to_have_value("正确")
    assert not archive.originals()


def test_admin_upload(visit, tmp_path):
    page, archive, _ = visit
    folder = tmp_path / "fixture"
    folder.mkdir()
    (folder / "一起导入.jpg").write_bytes(JPEG)
    (folder / "一起导入.gif").write_bytes(GIF)
    page.goto(BASE + "/admin/#/pictures")
    page.get_by_label("图片格式").select_option("gif")
    expect(page.locator("#rows tr")).to_have_count(1)
    expect(page.locator("#rows .gif-badge")).to_be_visible()
    assert not archive.originals()
    archive.phase = "detail"
    page.locator("#rows .row-button").click()
    archive.phase = "manual"
    page.locator(".gif-toggle").click()
    decoded(page, '.shot img[src*="size=original"]:visible')
    expect(page.locator(".shot img:visible")).to_have_count(1)
    archive.phase = "list"
    page.keyboard.press("Escape")
    expect(page.get_by_label("图片格式")).to_have_value("gif")
    page.locator("#open-upload").click()
    with page.expect_file_chooser() as choose:
        page.get_by_text("选图片，或者拖到这里").click()
    assert "image/gif" in choose.value.element.get_attribute("accept")
    choose.value.set_files({"name": "损坏.gif", "mimeType": "image/gif", "buffer": GIF[:-3]})
    expect(page.locator(".upload-row .problem")).to_have_text("GIF 尾帧损坏")
    with page.expect_file_chooser() as choose:
        page.get_by_text("上传文件夹", exact=True).click()
    choose.value.set_files(folder)
    page.locator(".dialog-upload").evaluate("""(el, data) => {
        const dropped = new DataTransfer();
        dropped.items.add(new File([Uint8Array.from(data)], '拖放.gif', {type:'image/gif'}));
        el.dispatchEvent(new DragEvent('drop', {dataTransfer: dropped, bubbles:true, cancelable:true}));
    }""", list(SINGLE))
    send = page.get_by_role("button", name="加入待审核 3 张")
    expect(send).to_be_enabled()
    preview = page.locator('.upload-row[aria-label="一起导入.gif"] img')
    expect(preview).to_be_visible()
    assert preview.evaluate("img => fetch(img.src).then(r => r.blob()).then(b => b.type)") == "image/png"
    screenshot(page, "admin-upload")
    send.click()
    expect(page.locator(".upload-row")).to_have_count(1)
    assert dict(archive.uploaded) == {"一起导入.gif": GIF, "一起导入.jpg": JPEG, "拖放.gif": SINGLE}
    assert len(archive.originals()) == 1


def test_review_folder_failures(visit, tmp_path):
    page, archive, _ = visit
    folder = tmp_path / "batch"
    folder.mkdir()
    bad = [f"{i:02d}-尾帧损坏.gif" for i in range(26)]
    for name in bad:
        (folder / name).write_bytes(GIF[:-3])
    (folder / "正常.gif").write_bytes(GIF)
    page.goto(BASE + "/admin/#/review")
    with page.expect_file_chooser() as choose:
        page.get_by_role("button", name="选文件夹", exact=True).first.click()
    choose.value.set_files(folder)
    notice = page.get_by_role("alert")
    expect(notice).to_contain_text("26 个文件收不了")
    summary = notice.locator("summary")
    summary.focus()
    page.keyboard.press("Enter")
    listing = notice.get_by_role("list", name="失败文件和原因")
    expect(listing.get_by_role("listitem")).to_have_text([f"{name}（GIF 尾帧损坏）" for name in bad])
    page.keyboard.press("Tab")
    expect(listing).to_be_focused()
    page.keyboard.press("End")
    expect(listing.get_by_role("listitem").last).to_be_in_viewport()
    expect(notice.get_by_role("button", name="撤销")).to_be_in_viewport()
    assert not archive.originals()
    assert archive.uploaded == [("正常.gif", GIF)]
    screenshot(page, "admin-failures")
    notice.get_by_role("button", name="知道了").click()
    expect(notice).to_have_count(0)


def test_replaced_gallery_cover(visit):
    page, archive, _ = visit
    images = []
    page.on("response", lambda r: images.append((r.url, r.headers["content-type"]))
            if "/memes/2/image" in r.url else None)
    page.goto(BASE + "/explore")
    target = '[data-code="NW-000002"]'

    assert corner_alpha(decoded(page, target + " img")) == 255
    # 新搜索仍包括同编号的卡片。封面像素要和 GIF 标识一起刷新。
    archive.replaced = 2
    page.locator('input[type="search"]').fill("色块")
    expect(page.locator(target + " .gif-badge")).to_be_visible()
    assert corner_alpha(decoded(page, target + " img")) == 0
    archive.replaced = None
    page.locator('input[type="search"]').fill("色块 2")
    expect(page.locator(target + " .gif-badge")).to_have_count(0)
    assert corner_alpha(decoded(page, target + " img")) == 255
    assert [mime for _, mime in images] == ["image/jpeg", "image/png", "image/jpeg"]
    assert len({url for url, _ in images}) == 3
    assert all("size=640" in url for url, _ in images)
    assert not archive.originals()


def test_replaced_original_after_playback(visit):
    page, archive, _ = visit
    originals = []
    page.on("response", lambda r: originals.append((r.url, r.headers["content-type"]))
            if "/memes/1/image?size=original" in r.url else None)
    page.goto(BASE + "/explore")
    card = page.locator('[data-code="NW-000001"]')
    card.click()
    archive.phase = "detail"
    page.locator(".action-open").click()
    playing = '.picture-stage img[src*="size=original"]:visible'
    decoded(page, playing)
    archive.phase = "list"
    page.locator(".picture-back").click()
    page.emulate_media(reduced_motion="reduce")
    archive.replaced = 1
    card.click()
    archive.phase = "replaced"
    page.locator(".action-open").click()
    static = decoded(page, playing)
    expect(page.locator(".gif-toggle")).to_have_count(0)
    assert corner_alpha(static) == 255
    assert [mime for _, mime in originals] == ["image/gif", "image/jpeg"]
    assert originals[0][0] != originals[1][0]
    assert len(archive.originals()) == 1


def test_replaced_static_cache(visit):
    page, archive, _ = visit
    page.emulate_media(reduced_motion="reduce")
    page.goto(BASE + "/explore?media_type=static")
    expect(page.locator(".gallery .card")).to_have_count(40)
    # 刷新时保留缓存卡片，暂扣旧的静态图列表，等详情先返回新格式。
    old = []
    url = re.compile(r"/api/v1/memes\?.*media_type=static")
    page.route(url, lambda route: old.append(route), times=1)
    page.reload()
    page.locator('[data-code="NW-000002"]').click()
    assert len(old) == 1
    pending = old[0]
    response = page_of([record(i) for i in range(2, 102, 2)], parse_qs(urlsplit(pending.request.url).query))
    archive.phase = "replaced"
    archive.replaced = 2
    page.locator(".action-open").click()
    toggle = page.locator(".gif-toggle")
    expect(toggle).to_have_text("播放 GIF")
    decoded(page, ".picture-stage img:visible")
    assert not archive.originals()
    with page.expect_request_finished(lambda request: request == pending.request):
        pending.fulfill(json=response)
    page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    expect(toggle).to_have_text("播放 GIF")
    expect(page.locator('.picture-stage img[src*="size=original"]')).to_have_count(0)
    assert not archive.originals()
    archive.phase = "manual"
    toggle.click()
    decoded(page, '.picture-stage img[src*="size=original"]:visible')
    assert len(archive.originals()) == 1


@pytest.mark.parametrize("media,picture,count", [("static", 2, 50), ("gif", 1, 51)])
def test_replaced_filtered_list(visit, media, picture, count):
    page, archive, _ = visit
    page.emulate_media(reduced_motion="reduce")
    url = BASE + "/explore?media_type=" + media
    page.goto(url)
    cards = page.locator(".gallery .card")
    expect(cards).to_have_count(40)
    page.evaluate("scrollTo(0, document.body.scrollHeight)")
    expect(cards).to_have_count(count)
    page.evaluate("scrollTo(0, 0)")
    target = page.locator(f'[data-code="NW-{picture:06d}"]')
    target.click()
    # 分页已完成，管理员换图。返回时暂扣重新取的第一页，核对旧卡片立即消失。
    archive.replaced = picture
    archive.phase = "replaced"
    page.locator(".action-open").click()
    if media == "static":
        expect(page.locator(".gif-toggle")).to_have_text("播放 GIF")
    else:
        decoded(page, '.picture-stage img[src*="size=original"]:visible')
    waiting = []
    page.route(re.compile(r"/api/v1/memes\?.*media_type=" + media), lambda route: waiting.append(route), times=1)
    archive.phase = "list"
    page.locator(".picture-back").click()
    expect(page).to_have_url(url)
    expect(target).to_have_count(0)
    expect(page.locator(".gallery")).to_have_attribute("aria-busy", "true")
    assert len(waiting) == 1
    query = parse_qs(urlsplit(waiting[0].request.url).query)
    assert "cursor" not in query and query["limit"] == ["50"]
    archive.handle(waiting[0])
    expect(page.locator(".gallery")).to_have_attribute("aria-busy", "false")
    expect(cards).to_have_count(count - 1)
    expect(page.locator(".gallery .gif-badge")).to_have_count(0 if media == "static" else count - 1)
    assert not archive.originals()


def test_cached_gif_waits_for_detail_and_can_retry(visit):
    page, archive, _ = visit
    page.goto(BASE + "/explore?media_type=gif")
    page.locator('[data-code="NW-000001"]').click()
    waiting = []
    page.route(BASE + "/api/v1/memes/1", lambda route: waiting.append(route), times=1)
    archive.phase = "detail"
    page.locator(".action-open").click()
    decoded(page, '.picture-stage img[src*="size=640"]:visible')
    expect(page.locator(".gif-toggle")).to_have_count(0)
    assert not archive.originals()
    waiting[0].fulfill(status=503, json={"detail": "暂时无法确认格式"})
    archive.phase = "retry"
    page.get_by_role("button", name="再试一次", exact=True).click()
    decoded(page, '.picture-stage img[src*="size=original"]:visible')
    assert len(archive.originals()) == 1


def test_cover_retry(visit):
    page, archive, _ = visit
    page.emulate_media(reduced_motion="reduce")
    archive.phase = "detail"
    archive.fail_cover = True
    page.goto(BASE + "/picture/NW-000001")
    retry = page.get_by_role("button", name="封面加载失败，重试")
    expect(retry).to_be_visible()
    archive.phase = "retry"
    archive.fail_cover = False
    retry.click()
    decoded(page, ".picture-stage img:visible")
    expect(page.locator(".gif-toggle")).to_have_text("播放 GIF")
    assert not archive.originals()


@pytest.mark.parametrize("visit", ["desktop", "mobile"], indirect=True)
def test_share_static_cover(visit):
    page, archive, mode = visit
    page.add_init_script("""
        async function save(file) {
            window.received = {type:file.type, bytes:Array.from(new Uint8Array(await file.arrayBuffer()))};
        }
        Object.defineProperty(navigator, "clipboard", {value:{
            write: async ([item]) => save(await item.getType("image/png"))
        }});
        Object.defineProperty(navigator, "canShare", {value: () => true});
        Object.defineProperty(navigator, "share", {value: ({files}) => save(files[0])});
    """)
    archive.phase = "detail"
    page.goto(BASE + "/picture/NW-000001")
    decoded(page, '.picture-stage img[src*="size=original"]:visible')
    send = page.locator(".picture-send")
    expect(send).to_have_text("分享封面" if mode == "mobile" else "复制封面")
    send.click()
    page.wait_for_function("() => Boolean(window.received)")
    received = page.evaluate("window.received")
    assert received["type"] == "image/png" and len(archive.originals()) == 1
    with Image.open(BytesIO(bytes(received["bytes"]))) as image, Image.open(BytesIO(COVER)) as cover:
        assert image.format == "PNG" and image.n_frames == 1
        assert image.convert("RGBA").tobytes() == cover.convert("RGBA").tobytes()
