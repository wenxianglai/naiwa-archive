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
from urllib.parse import urlsplit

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
