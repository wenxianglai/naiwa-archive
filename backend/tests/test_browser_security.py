"""Browser policy tested without a deployment or a real user account."""
import os
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.browser_security import allowed_origins
from app.mock import create_fixture_app
from tests.auth_helpers import signup

WEB = "https://archive.example"
API = "https://api.archive.example"
LOCAL = "http://127.0.0.1:5173"


def test_origin_config_is_an_exact_list():
    for value in ("", "*", "null", WEB + ",", WEB + "/", WEB + "/app", WEB + "?q", WEB + "#",
                  WEB + ":0", WEB + ":65536", WEB + "," + LOCAL, "https://*.example",
                  "http://localhost.example", "http://archive.example", "https://a@archive.example",
                  "https://bad host", "https://[::1", "https://bad\\host"):
        with patch.dict(os.environ, NAIWA_ORIGINS=value), pytest.raises(ValueError, match="NAIWA_ORIGINS"):
            allowed_origins()
    with patch.dict(os.environ, NAIWA_ORIGINS=f"{LOCAL}, http://[::1]:5173"):
        assert allowed_origins() == {LOCAL, "http://[::1]:5173"}


class BrowserSecurity(IsolatedAsyncioTestCase):
    async def api(self, *, origins=WEB, base=API, peer="127.0.0.1", mount=""):
        with patch.dict(os.environ, NAIWA_ORIGINS=origins, NAIWA_SECURE_COOKIE="0"):
            app = create_fixture_app()
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.app = app
        if mount:
            parent = FastAPI()
            parent.mount(mount, app)
            app = parent
        return await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=app, client=(peer, 4444), raise_app_exceptions=False),
            base_url=base + mount + "/api/v1/",
        ))

    async def test_local_docs_and_write_fallback_only_on_loopback(self):
        api = await self.api(origins=LOCAL, base="http://localhost:8000")
        docs = await api.get("http://localhost:8000/docs")
        assert "strict-transport-security" not in docs.headers
        assert docs.status_code == 200 and "swagger-ui" in docs.text
        assert "content-security-policy" not in docs.headers
        assert (await api.get("http://localhost:8000/openapi.json")).status_code == 200
        assert (await api.post("auth/logout")).status_code == 200
        assert (await api.post("auth/logout", headers={"Sec-Fetch-Site": "same-origin"})).status_code == 200
        for site in ("same-site", "cross-site", "none"):
            assert (await api.post("auth/logout", headers={"Sec-Fetch-Site": site})).status_code == 403
        assert (await api.get("me", headers={"Host": "other.example"})).status_code == 403
        remote = await self.api(origins=LOCAL, base="http://localhost", peer="192.0.2.5")
        assert (await remote.get("memes", headers={"Origin": LOCAL})).status_code == 403

    async def test_https_and_private_docs(self):
        api = await self.api()
        for path in ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"):
            assert (await api.get(API + path)).status_code == 404
        for method in ("GET", "POST", "OPTIONS"):
            response = await api.request(method, "http://api.archive.example/api/v1/auth/logout", headers={
                "Origin": WEB, "X-Forwarded-Proto": "https", "Access-Control-Request-Method": "POST",
            })
            assert response.status_code == 403
            assert response.json()["error"]["code"] == "FORBIDDEN"
            assert "strict-transport-security" not in response.headers
            assert "location" not in response.headers

    async def test_origin_required_even_for_bodyless_writes(self):
        api = await self.api()
        api.headers["Origin"] = WEB
        await signup(api)
        del api.headers["Origin"]
        for headers in ([], [("Sec-Fetch-Site", "same-origin")], [("Origin", "null")],
                        [("Origin", WEB + ".invalid")], [("Origin", WEB), ("Origin", WEB)]):
            for method, path in (("PATCH", "me"), ("PUT", "memes/1/like"), ("DELETE", "me"),
                                 ("POST", "auth/logout"), ("POST", "me/logout-all")):
                response = await api.request(method, path, headers=headers)
                assert response.status_code == 403
                assert "access-control-allow-origin" not in response.headers
        assert (await api.get("me")).status_code == 200
        assert (await api.post("auth/logout", headers={"Origin": WEB})).status_code == 200
        assert (await api.get("me")).status_code == 401

    async def test_preflight_and_media_types(self):
        api = await self.api()
        headers = {"Origin": WEB, "Access-Control-Request-Method": "PATCH",
                   "Access-Control-Request-Headers": "Content-Type"}
        preflight = await api.options("me", headers=headers)
        assert preflight.status_code == 200
        assert preflight.headers["access-control-allow-origin"] == WEB
        assert preflight.headers["access-control-allow-credentials"] == "true"
        assert preflight.headers["x-content-type-options"] == "nosniff"
        blocked = await api.options("me", headers={**headers, "Origin": "https://other.example"})
        assert blocked.status_code == 400 and "access-control-allow-origin" not in blocked.headers
        api.headers["Origin"] = WEB
        for types in ([], ["text/plain"], ["multipart/form-data"], ["application/x-www-form-urlencoded"],
                      ["application/json", "text/plain"]):
            response = await api.post("auth/register", content=b"{}",
                                      headers=[("Content-Type", value) for value in types])
            assert response.status_code == 415
            assert response.json()["error"]["code"] == "INVALID_ARGUMENT"
            assert response.headers["access-control-allow-origin"] == WEB
        response = await api.post("auth/logout", content=b"{}", headers={"Content-Type": "application/json; charset=utf-8"})
        assert response.status_code == 200
        for path in ("auth/logout", "auth/login"):
            unsupported = await api.post(path, content=b"{}", headers={"Content-Type": "text/plain"})
            assert unsupported.status_code == 415
        assert "Retry-After" in response.headers["access-control-expose-headers"]

    async def test_mounted_cookie_path_and_policy(self):
        api = await self.api(mount="/archive")
        assert (await api.post("auth/logout")).status_code == 403
        api.headers["Origin"] = WEB
        await signup(api)
        cookie, = api.cookies.jar
        assert cookie.path == "/archive/api/v1" and cookie.secure
        assert (await api.get("me")).status_code == 200
        response = await api.post("auth/logout")
        assert "Path=/archive/api/v1" in response.headers["set-cookie"]
        assert not api.cookies

    async def test_headers_for_media_json_and_errors(self):
        api = await self.api()

        @self.app.get("/api/v1/exception")
        async def broken():
            raise RuntimeError("internal-only")

        for url, status in (("memes", 200), ("memes/1/image?size=320", 200), ("me", 401),
                            ("missing", 404), ("exception", 500)):
            res = await api.get(url)
            assert res.status_code == status
            assert res.headers["cache-control"] == "private, no-store"
            assert res.headers["strict-transport-security"] == "max-age=31536000"
            assert res.headers["x-frame-options"] == "DENY"
            assert res.headers["referrer-policy"] == "no-referrer"
            assert "frame-ancestors 'none'" in res.headers["content-security-policy"]
            assert b"internal-only" not in res.content
