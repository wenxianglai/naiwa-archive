import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient

from app.main import create_app
from scripts.local_https import ORIGIN, mount_website
from tests.stores import store


class LocalHTTPS(IsolatedAsyncioTestCase):
    async def test_local_site_isolates_the_gallery_and_only_serves_built_files(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        engine = self.enterContext(store(root))
        dist = root / "dist"
        for folder in ("assets", "images", "video"):
            (dist / folder).mkdir(parents=True)
        (dist / "index.html").write_text("<main>gallery</main>")
        (dist / "assets/site.js").write_text("void 0")
        (dist / "private.txt").write_text("private")
        with patch.dict(os.environ, NAIWA_ORIGINS=ORIGIN):
            app = create_app(root, engine=engine)
        mount_website(app, dist)
        async with app.router.lifespan_context(app), AsyncClient(
            transport=ASGITransport(app=app), base_url=ORIGIN
        ) as client:
            for path in ("/", "/login", "/signup", "/picture/NW-000001", "/user/1", "/profile.html"):
                result = await client.get(path)
                assert result.text == "<main>gallery</main>"
                assert "frame-ancestors 'none'" in result.headers["content-security-policy"]
            assert (await client.get("/assets/site.js")).text == "void 0"
            for path in ("/admin/", "/private.txt", "/docs", "/openapi.json"):
                assert (await client.get(path)).status_code == 404
            assert (await client.get("/login", headers={"Host": "other.example"})).status_code == 403
            assert (await client.get(ORIGIN.replace("https:", "http:") + "/login")).status_code == 403
            assert (await client.get("/api/v1/me")).status_code == 401
            assert (await client.post("/api/v1/auth/logout")).status_code == 403
            assert (await client.post("/api/v1/auth/logout", headers={"Origin": ORIGIN})).status_code == 200
