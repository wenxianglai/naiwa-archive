import asyncio
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import AuthThrottle
from tests.auth_helpers import NEW, PASSWORD
from tests.stores import store


class AuthThrottleTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.engine = self.enterContext(store(root))
        with patch.dict(os.environ, NAIWA_ORIGINS="https://gallery.example"):
            apps = [create_app(root, engine=engine) for engine in (self.engine, self.engine.execution_options())]
        for app in apps:
            await self.enterAsyncContext(app.router.lifespan_context(app))
        self.a = await self.client(apps[0], "192.0.2.1")
        self.b = await self.client(apps[1], "192.0.2.1")
        self.other = await self.client(apps[1], "192.0.2.2")

    async def client(self, app, host):
        return await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=app, client=(host, 1234)),
            base_url="https://gallery.example/api/v1/", headers={"Origin": "https://gallery.example"},
        ))

    async def test_apps_share_peer_limit_without_using_forwarded_headers(self):
        for index in range(11):
            client = (self.a, self.b)[index % 2]
            response = await client.post("auth/login", json={"user_id": 100 + index, "password": PASSWORD},
                                         headers={"X-Forwarded-For": f"198.51.100.{index + 1}"})
            assert response.status_code == (401 if index < 10 else 429)
        assert response.json()["error"]["code"] == "RATE_LIMITED"
        assert response.headers["Retry-After"] == "60"
        response = await self.other.post("auth/login", json={"user_id": 110, "password": PASSWORD})
        assert response.status_code == 401

    async def test_apps_and_peers_share_atomic_target_limit_by_operation(self):
        attempts = [
            ("auth/login", {"user_id": 120, "password": PASSWORD}, "INVALID_CREDENTIALS"),
            ("auth/reset-password", {"user_id": 120, "recovery_code": "invalid", "new_password": NEW * 2},
             "INVALID_RECOVERY"),
        ]
        for path, body, error in attempts:
            with self.subTest(path=path):
                responses = await asyncio.gather(*[
                    client.post(path, json=body) for client in (self.a, self.other) * 6
                ])
                assert sorted(response.status_code for response in responses) == [401] * 10 + [429] * 2
                assert {response.json()["error"]["code"] for response in responses} == {error, "RATE_LIMITED"}
                response = await self.other.post(path, json={**body, "user_id": 121})
                assert response.status_code == 401

    async def test_login_name_and_number_share_target_limit_across_peers(self):
        created = await self.a.post("auth/register", json={
            "username": "小蛙", "login_name": "FrogName", "password": PASSWORD * 2,
        })
        user_id = created.json()["data"]["id"]
        for identity in [{"login_name": "FrogName"}, {"login_name": "frogname"}] * 5:
            assert (await self.a.post("auth/login", json={**identity, "password": NEW})).status_code == 401
        limited = await self.other.post("auth/login", json={"user_id": user_id, "password": PASSWORD * 2})
        assert limited.status_code == 429
        assert (await self.other.post("auth/login", json={"login_name": "unknown", "password": NEW})).status_code == 401

    async def test_denial_does_not_extend_the_window(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        body = {"user_id": 130, "recovery_code": "invalid", "new_password": NEW * 2}
        with patch("app.services.accounts.datetime", wraps=datetime) as clock:
            clock.now.return_value = start
            assert (await self.other.post("auth/login", json={"user_id": 131, "password": PASSWORD})).status_code == 401
            assert (await self.a.post("auth/reset-password", json=body)).status_code == 401
            clock.now.return_value = start + timedelta(seconds=59)
            for _ in range(9):
                assert (await self.a.post("auth/reset-password", json=body)).status_code == 401
            assert (await self.a.post("auth/reset-password", json=body)).status_code == 429
            assert (await self.other.post("auth/reset-password", json=body)).status_code == 429
            clock.now.return_value = start + timedelta(seconds=60)
            for _ in range(10):
                assert (await self.b.post("auth/reset-password", json=body)).status_code == 401
            assert (await self.b.post("auth/reset-password", json=body)).status_code == 429
        with Session(self.engine) as db:
            assert db.scalar(select(AuthThrottle.bucket_hash).where(
                AuthThrottle.expires_at <= start + timedelta(seconds=60))) is None
