import os
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient

from app.main import create_app
from tests.auth_helpers import PASSWORD, USERNAME, signup
from tests.stores import store

SITE = "https://gallery.example"


class LoginSecurity(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        engine = self.enterContext(store(root))
        self.root, self.engine = root, engine
        with patch.dict(os.environ, NAIWA_ORIGINS=SITE, NAIWA_SECURE_COOKIE="0"):
            app = create_app(root, engine=engine)
        self.app = app
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.api = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=app), base_url=SITE + "/api/v1/", headers={"Origin": SITE}))

    def test_insecure_or_ambiguous_origins_fail_startup(self):
        for value in ("*", "null", "", "http://gallery.example", SITE + "/path",
                      "https://user@gallery.example", SITE + ",http://localhost:5173"):
            with self.subTest(origin=value), patch.dict(os.environ, NAIWA_ORIGINS=value):
                with self.assertRaises(ValueError):
                    create_app()

    async def test_local_mode_rejects_remote_peers_and_hosts(self):
        with patch.dict(os.environ, NAIWA_ORIGINS="http://127.0.0.1:5173"):
            app = create_app(self.root, engine=self.engine)
        for peer, host in [("192.0.2.1", "localhost"), ("127.0.0.1", "gallery.example")]:
            async with AsyncClient(transport=ASGITransport(app=app, client=(peer, 1234))) as client:
                result = await client.post(f"http://{host}/api/v1/auth/login", json={})
                assert result.status_code == 403

    async def test_mount_preserves_write_checks_and_cookie_scope(self):
        async with AsyncClient(transport=ASGITransport(app=self.app, root_path="/gallery"),
                               base_url=SITE + "/gallery/api/v1/") as client:
            assert (await client.post("auth/logout")).status_code == 403
            client.headers["Origin"] = SITE
            assert (await client.post("auth/login", content=b"{}")).status_code == 415
            await signup(client)
            assert (await client.get("me")).status_code == 200
            result = await client.post("auth/logout")
            assert "Path=/gallery/api/v1" in result.headers["set-cookie"]
            assert not client.cookies

    async def test_origin_and_transport_checks_precede_session_changes(self):
        account = await signup(self.api)
        payload = {"user_id": account["data"]["id"], "password": PASSWORD}
        del self.api.headers["Origin"]
        for headers in ({}, {"Origin": "null"}, {"Origin": "https://other.example"},
                        [("Origin", SITE), ("Origin", "https://other.example")]):
            for path in ("auth/login", "auth/logout"):
                response = await self.api.post(path, headers=headers, json=payload)
                assert response.status_code == 403 and "set-cookie" not in response.headers
                assert "no-store" in response.headers["cache-control"]
        self.api.headers["Origin"] = SITE
        insecure = await self.api.post("http://gallery.example/api/v1/auth/login", json=payload,
                                       headers={"X-Forwarded-Proto": "https"})
        assert insecure.status_code == 403 and "set-cookie" not in insecure.headers
        assert (await self.api.get("me")).json()["data"] == account["data"]
        logout = await self.api.post("auth/logout")
        assert logout.status_code == 200 and "secure" in logout.headers["set-cookie"].lower()
        assert (await self.api.get("me")).status_code == 401

    async def test_new_password_rules_and_session_rotation(self):
        password = token_urlsafe(12)[:6]
        short = password[:-1]
        invalid = await self.api.post("auth/register", json={"username": USERNAME, "password": short})
        assert invalid.status_code == 422 and short not in invalid.text
        account = await signup(self.api, password=password)
        old = self.api.cookies["naiwa_session"]
        login = await self.api.post("auth/login", json={"user_id": account["data"]["id"], "password": password})
        assert login.status_code == 200 and self.api.cookies["naiwa_session"] != old
        assert (await self.api.get("me", headers={"Cookie": f"naiwa_session={old}"})).status_code == 401
        change = await self.api.put("me/password", json={"current_password": password, "new_password": short})
        assert change.status_code == 422
        reset = {"user_id": account["data"]["id"], "recovery_code": account["recovery_code"]}
        for invalid_password in (short, "🐸" * 129):
            result = await self.api.post("auth/reset-password", json={**reset, "new_password": invalid_password})
            assert result.status_code == 422 and account["recovery_code"] not in result.text
        new = "🐸" * 6
        assert (await self.api.post("auth/reset-password", json={**reset, "new_password": new})).status_code == 200
        assert (await self.api.get("me")).status_code == 401
        assert (await self.api.post("auth/login", json={"user_id": reset["user_id"], "password": new})).status_code == 200
        updated = await self.api.put("me/password", json={"current_password": new, "new_password": password})
        assert updated.status_code == 200 and (await self.api.get("me")).status_code == 401

    async def test_credentials_require_bounded_json_and_never_echo_extra_fields(self):
        for mime in ("", "text/plain", "application/x-www-form-urlencoded", "multipart/form-data"):
            headers = {"Content-Type": mime} if mime else {}
            response = await self.api.post("auth/login", content=b"{}", headers=headers)
            assert response.status_code == 415 and response.json()["error"]["code"] == "INVALID_ARGUMENT"
        secret = token_urlsafe(24)
        bad = await self.api.post("auth/login", json={"user_id": 1, "password": secret, secret: True})
        assert bad.status_code == 422 and secret not in bad.text

        async def stream():
            for _ in range(33):
                yield b" " * 1024

        for content in (b" " * 32769, stream()):
            response = await self.api.post("auth/login", content=content, headers={"Content-Type": "application/json"})
            assert response.status_code == 413 and response.json()["error"]["code"] == "INVALID_ARGUMENT"
            assert "no-store" in response.headers["cache-control"]
