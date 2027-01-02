"""Run after both builds. Real loopback Admin + public API, temporary SQLite, no model or cloud."""
from contextlib import asynccontextmanager
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from socket import socket
import sys
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from playwright.sync_api import expect, sync_playwright
import pytest
import uvicorn

FRONTEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(FRONTEND.parent / "backend"))
from app import database
from tests.gif_samples import gif_bytes


def test_gif_demo_never_calls_configured_model_on_restore(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from unittest.mock import patch

    monkeypatch.syspath_prepend(str(FRONTEND.parent))
    monkeypatch.setattr(database, "dotenv_values", lambda *a, **kw: {})
    monkeypatch.setenv("NAIWA_LIGHT_MODELS", "")
    monkeypatch.setenv("NAIWA_EXPLORE_DUAL_DIR", str(tmp_path / "features"))
    from frontend.demo.library import create_gif_demo_app

    with patch("admin.manage.precompute") as prepare, TestClient(
        create_gif_demo_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 51022),
        headers={"X-Naiwa-Admin": "1"},
    ) as client:
        library = client.get("/admin/library")
        assert library.is_success, library.text
        items = library.json()["items"]
        rows = [{"id": m["id"], "digest": m["digest"], "previous": {k: m[k] for k in ("tag", "series", "name")}}
                for m in items if m["id"] in (1, 25)]
        assert len(rows) == 2
        for action in ("trash", "restore"):
            response = client.post("/admin/batch", json={"action": action, "rows": rows})
            assert response.json() == {"count": 2}
        prepare.assert_not_called()


@pytest.fixture
def gallery(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "dotenv_values", lambda *a, **kw: {})
    for name in tuple(os.environ):
        if name.startswith("NAIWA_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("NAIWA_LIGHT_MODELS", "")
    from admin.server import create_app as admin_app
    from app.main import create_app
    from app.models import Base

    root = tmp_path / "gallery"
    engine = database.fixture_database(root)
    Base.metadata.create_all(engine)
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    public = create_app(root, engine=engine)
    admin = admin_app(root, engine=engine, inbox=inbox, cloud=True)

    @asynccontextmanager
    async def lifespan(app):
        async with public.router.lifespan_context(public), admin.router.lifespan_context(admin):
            yield

    server_app = FastAPI(lifespan=lifespan)
    server_app.mount("/admin", admin)
    for folder in ("assets", "images"):
        server_app.mount("/" + folder, StaticFiles(directory=FRONTEND / "dist" / folder))

    @server_app.get("/picture/{code}")
    @server_app.get("/categories")
    @server_app.get("/explore")
    def explore():
        return FileResponse(FRONTEND / "dist/index.html")

    @server_app.get("/preload.js")
    def preload():
        return FileResponse(FRONTEND / "dist/preload.js", media_type="text/javascript")

    server_app.mount("/", public)
    with socket() as local:
        local.bind(("127.0.0.1", 0))
        local.listen()
        server = uvicorn.Server(uvicorn.Config(server_app, log_level="error", proxy_headers=False, ws="none"))
        thread = Thread(target=server.run, kwargs={"sockets": [local]}, daemon=True)
        thread.start()
        try:
            yield "http://127.0.0.1:" + str(local.getsockname()[1]), root
        finally:
            server.should_exit = True
            thread.join(15)
            assert not thread.is_alive()


def test_mixed_upload_approval_phone_download_and_unlist(gallery, tmp_path):
    base, storage = gallery
    proof = Path(os.getenv("GIF_UI_PROOF") or tmp_path)
    proof.mkdir(parents=True, exist_ok=True)
    raw = gif_bytes()
    digest = sha256(raw).hexdigest()
    folder = tmp_path / "samples"
    folder.mkdir()
    (folder / "1.gif").write_bytes(raw)
    Image.new("RGB", (200, 200), "#5c8060").save(folder / "2.jpg")
    network = []
    errors = []
    phase = "upload"

    def record(response):
        url = response.url.removeprefix(base)
        if "/image" in url and not url.startswith("/images/"):
            mime = response.headers.get("content-type")
            network.append(dict(phase=phase, url=url, status=response.status, mime=mime))

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        context = browser.new_context(viewport={"width": 1280, "height": 880}, service_workers="block")
        context.route("**/*", lambda route: route.continue_() if urlsplit(route.request.url).hostname == "127.0.0.1"
                      else route.abort())
        page = context.new_page()
        page.set_default_timeout(20000)
        expect.set_options(timeout=16000)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("response", record)
        page.goto(base + "/admin/#/pictures")
        page.locator("#open-upload").click()
        with page.expect_file_chooser() as choose:
            page.get_by_text("上传文件夹", exact=True).click()
        choose.value.set_files(folder)
        page.get_by_role("button", name="加入待审核 2 张").click()
        expect(page.locator(".upload-row")).to_have_count(0)

        phase = "queue"
        page.goto(base + "/admin/#/review")
        expect(page.locator("#fact-name")).to_have_text("1.gif")
        expect(page.locator("#queue .gif-badge")).to_have_count(1)
        expect(page.locator(".gif-toggle")).to_have_text("播放 GIF")
        assert not any(row["mime"] == "image/gif" for row in network)
        assert context.request.get(base + "/api/v1/memes").json()["total"] == 0
        phase = "review"
        page.locator(".gif-toggle").click()
        page.locator('#picture img[src$="/image"]:visible').evaluate("img => img.decode()")
        page.locator("#picture-name").fill("人工审核")
        page.screenshot(path=proof / "live-admin.png")
        page.locator("#accept").click()
        expect(page.locator("#fact-name")).to_have_text("2.jpg")
        with page.expect_response(lambda r: r.url.endswith("/accept") and r.request.method == "POST") as accepted:
            page.locator("#accept").click()
        assert accepted.value.ok
        rows = context.request.get(base + "/api/v1/memes?sort=oldest").json()["data"]
        assert [row["id"] for row in rows] == [1, 2]
        assert rows[0]["media_type"] == "gif" and "media_type" not in rows[1]
        assert (storage / "original/1.gif").read_bytes() == raw

        phase = "list"
        page.set_viewport_size({"width": 390, "height": 844})
        page.emulate_media(reduced_motion="reduce")
        with page.expect_response(base + "/preload.js") as preload:
            page.goto(base + "/explore")
        assert preload.value.body() == (FRONTEND / "dist/preload.js").read_bytes()
        group = page.get_by_role("group", name="图片格式")
        group.get_by_text("GIF", exact=True).click()
        expect(page.locator(".gallery .gif-badge")).to_have_count(1)
        page.locator(".gallery img").first.evaluate("img => img.decode()")
        page.screenshot(path=proof / "live-mobile-list.png")
        page.locator('[data-code="NW-000001"]').click()
        page.locator(".action-open").click()
        expect(page.locator(".gif-toggle")).to_have_text("播放 GIF")
        page.locator(".picture-stage img:visible").evaluate("img => img.decode()")
        page.screenshot(path=proof / "live-reduced.png")
        covers = [r for r in network if r["phase"] == "list" and "/memes/1/image" in r["url"]]
        assert covers and all(r["mime"] == "image/png" and "size=original" not in r["url"] for r in covers)
        for size in ("320", "640"):
            response = context.request.get(base + "/api/v1/memes/1/image?size=" + size)
            with Image.open(BytesIO(response.body())) as cover:
                assert cover.size == (200, 200) and cover.format == "PNG"
                assert not getattr(cover, "is_animated", False) and cover.getpixel((0, 0))[3] == 0
        phase = "manual"
        page.locator(".gif-toggle").click()
        page.locator('.picture-stage img[src*="size=original"]:visible').evaluate("img => img.decode()")
        assert any(r["phase"] == phase and r["mime"] == "image/gif" for r in network)
        with page.expect_download() as download:
            page.locator(".picture-download").click()
        assert download.value.suggested_filename.endswith(".gif")
        saved = download.value.path().read_bytes()
        assert saved == raw and sha256(saved).hexdigest() == digest

        phase = "unlist"
        change = {"id": 1, "digest": digest, "previous": {k: rows[0][k] for k in ("name", "series", "tag")}}
        result = context.request.post(base + "/admin/batch", headers={"X-Naiwa-Admin": "1"},
                                      data={"action": "trash", "rows": [change]})
        assert result.ok, result.text()
        for path in ("", "/image?size=320", "/image?size=640", "/image?size=original", "/image?download=true"):
            assert context.request.get(base + "/api/v1/memes/1" + path).status == 404
        assert context.request.get(base + "/api/v1/memes?media_type=gif").json()["total"] == 0
        assert context.request.get(base + "/api/v1/memes/2/image").body() == (folder / "2.jpg").read_bytes()
        assert not errors
        (proof / "live.json").write_text(json.dumps(dict(network=network, imported=digest, bytes=len(raw),
                                                       downloaded=sha256(saved).hexdigest(), after_trash=404), indent=2))
        context.close()
        browser.close()


@pytest.fixture
def reduced(gallery, tmp_path):
    base, _ = gallery
    proof = Path(os.getenv("GIF_UI_PROOF") or tmp_path)
    proof.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        page = browser.new_page(reduced_motion="reduce", service_workers="block")
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/")
                   else route.abort())
        try:
            yield page, base, proof
            assert not errors
        finally:
            browser.close()


def approve(page, base, raw, name):
    headers = {"X-Naiwa-Admin": "1", "Content-Type": "application/octet-stream"}
    response = page.request.post(base + "/admin/inbox?name=" + name, headers=headers, data=raw)
    assert response.ok and response.json()["added"], response.text()
    digest = sha256(raw).hexdigest()
    accepted = page.request.post(f"{base}/admin/inbox/{digest}/accept", headers={"X-Naiwa-Admin": "1"},
                                 data={"tag": ["色块"], "series": "合成图"})
    assert accepted.ok and accepted.json()["id"] == 1, accepted.text()


def replace(page, base, previous, current):
    response = page.request.put(base + "/admin/library/1/image?name=new.gif", data=current, headers={
        "X-Naiwa-Admin": "1", "Content-Type": "application/octet-stream",
        "X-Previous-Digest": sha256(previous).hexdigest(),
    })
    assert response.ok and response.json()["digest"] == sha256(current).hexdigest(), response.text()


def pixel(locator):
    return locator.evaluate("""async img => {
        await img.decode();
        const canvas = document.createElement('canvas');
        const ctx = canvas.getContext('2d');
        ctx.drawImage(img, 0, 0);
        return Array.from(ctx.getImageData(75, 75, 1, 1).data);
    }""")


def test_reduced_motion_replacement_between_detail_and_original(reduced):
    page, base, proof = reduced
    jpeg = BytesIO()
    Image.new("RGB", (200, 200), "#5c8060").save(jpeg, "JPEG")
    raw = jpeg.getvalue()
    approve(page, base, raw, "one.jpg")
    gif = gif_bytes(marker=190)
    originals = []
    details = []

    def observe(response):
        path = urlsplit(response.url)
        if path.path == "/api/v1/memes/1":
            details.append(response.status)
        if path.path == "/api/v1/memes/1/image" and parse_qs(path.query).get("size") == ["original"]:
            originals.append((path.query, response.status, response.headers.get("content-type")))

    def swap(route):
        # The static detail has already been delivered. Keep the browser's request
        # pending until the Admin write has committed, then send it to the real API.
        replace(page, base, raw, gif)
        route.continue_()

    page.on("response", observe)
    page.route("**/memes/1/image?size=original*", swap, times=1)
    page.goto(base + "/explore")
    page.locator('[data-code="NW-000001"]').click()
    with page.expect_response(lambda r: "/memes/1/image?size=original" in r.url) as pending:
        page.locator(".action-open").click()
    assert pending.value.status == 409 and pending.value.json()["error"]["code"] == "MEDIA_CHANGED"
    expect(page.locator(".gif-toggle")).to_have_text("播放 GIF")
    assert pixel(page.locator(".picture-stage img:visible")) == [40, 180, 190, 255]
    assert details == [200, 200] and len(originals) == 1 and originals[0][1] == 409
    assert "revision" in parse_qs(originals[0][0])
    page.screenshot(path=proof / "live-replaced-before-play.png")
    page.locator(".gif-toggle").click()
    page.locator('.picture-stage img[src*="size=original"]:visible').evaluate("img => img.decode()")
    assert len(originals) == 2 and originals[1][1:] == (200, "image/gif")
    assert parse_qs(originals[1][0])["revision"] != parse_qs(originals[0][0])["revision"]
    (proof / "live-race.json").write_text(json.dumps(dict(details=details, originals=originals), indent=2))


def test_same_dimensions_gif_refreshes_pixels_on_search_detail_and_stop(reduced):
    page, base, proof = reduced
    first, second = gif_bytes(marker=0), gif_bytes(marker=190)
    approve(page, base, first, "one.gif")
    received = []
    page.on("response", lambda r: received.append(r.url) if r.headers.get("content-type") == "image/gif" else None)
    page.goto(base + "/explore")
    card = page.locator('[data-code="NW-000001"]')
    cover = card.locator("img")
    before = pixel(cover)
    old_src = cover.get_attribute("src")
    assert before == [40, 180, 0, 255]
    replace(page, base, first, second)
    with page.expect_response(lambda r: urlsplit(r.url).path == "/api/v1/memes" and "q=" in r.url):
        page.locator('input[type="search"]').fill("色块")
    expect(cover).not_to_have_attribute("src", old_src)
    after = {"list": pixel(cover)}
    assert after["list"] == [40, 180, 190, 255]
    card.click()
    page.locator(".action-open").click()
    toggle = page.locator(".gif-toggle")
    expect(toggle).to_have_text("播放 GIF")
    visible = page.locator(".picture-stage img:visible")
    after["detail"] = pixel(visible)
    assert not received
    toggle.click()
    expect(toggle).to_have_text("停止播放")
    page.locator('.picture-stage img[src*="size=original"]:visible').evaluate("img => img.decode()")
    toggle.click()
    expect(toggle).to_have_text("播放 GIF")
    after["stop"] = pixel(visible)
    page.locator(".picture-back").click()
    after["back"] = pixel(cover)
    assert all(value == [40, 180, 190, 255] for value in after.values())
    assert len(received) == 1
    (proof / "live-revision.json").write_text(json.dumps(dict(before=before, after=after, originals=received), indent=2))


def test_detail_replacement_refreshes_category_covers_and_download(reduced):
    page, base, _ = reduced
    jpeg = BytesIO()
    Image.new("RGB", (200, 200), "#5c8060").save(jpeg, "JPEG")
    raw = jpeg.getvalue()
    approve(page, base, raw, "one.jpg")
    page.goto(base + "/categories")
    topic = page.locator(".topic").filter(has_text="色块").first
    series = page.locator(".collection-cover").first
    for group in (topic, series):
        assert pixel(group.locator("img"))[3] == 255
        expect(group.locator(".gif-badge")).to_have_count(0)
    gif = gif_bytes(marker=190)
    replace(page, base, raw, gif)
    page.locator(".gallery .card").first.click()
    expect(page.locator(".gif-toggle")).to_have_text("播放 GIF")
    url = page.locator(".picture-download").get_attribute("href")
    version = parse_qs(urlsplit(url).query)["revision"]
    assert page.request.get(base + url).body() == gif
    page.locator(".picture-back").click()
    for group in (topic, series):
        expect(group.locator(".gif-badge")).to_have_count(1)
        cover = group.locator("img")
        assert pixel(cover) == [40, 180, 190, 255]
        assert parse_qs(urlsplit(cover.get_attribute("src")).query)["revision"] == version
    replace(page, base, gif, gif_bytes(marker=77))
    assert page.request.get(base + url).status == 409


def test_lite_rechecks_a_replaced_cover_without_autoplay(reduced):
    page, base, _ = reduced
    page.add_init_script("delete window.ResizeObserver")
    first, second = gif_bytes(), gif_bytes(marker=190)
    approve(page, base, first, "old.gif")
    originals = []
    page.on("response", lambda r: originals.append(r.url) if r.headers.get("content-type") == "image/gif" else None)

    def swap(route):
        replace(page, base, first, second)
        route.continue_()

    page.route("**/memes/1/image?size=640*", swap, times=1)
    with page.expect_response(lambda r: "/memes/1/image?size=640" in r.url and r.status == 200):
        page.goto(base + "/picture/NW-000001")
    assert pixel(page.locator("section img")) == [40, 180, 190, 255]
    assert not originals
    save = page.get_by_text("保存原图", exact=True).get_attribute("href")
    assert "revision=" in save and page.request.get(base + save).body() == second
    page.get_by_role("button", name="播放 GIF").click()
    page.locator('section img[src*="size=original"]').evaluate("img => img.decode()")
    assert len(originals) == 1
