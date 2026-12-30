"""Shared public quotas on isolated PostgreSQL and SQLite fixtures."""
import asyncio
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import AuthThrottle
from app.services.ingest import Metadata, ingest
from app.services.rate_limits import Limits
from scripts.export_contract import DOCS
from tests.auth_helpers import PASSWORD, NEW, signup
from tests.stores import store


class RateLimits(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.engine = self.enterContext(store(self.root))
        self.model = Mock(return_value=[])
        self.model.suggest.return_value = []
        with patch.dict(os.environ, NAIWA_ORIGINS="https://archive.example"):
            apps = [create_app(self.root, engine=engine)
                    for engine in (self.engine, self.engine.execution_options())]
        for app in apps:
            await self.enterAsyncContext(app.router.lifespan_context(app))
            app.state.finder = self.model

        async def client(app, host):
            return await self.enterAsyncContext(AsyncClient(
                transport=ASGITransport(app=app, client=(host, 1234)),
                base_url="https://archive.example/api/v1/", headers={"Origin": "https://archive.example"},
            ))

        self.first = await client(apps[0], "192.0.2.1")
        self.same = await client(apps[1], "192.0.2.1")
        self.other = await client(apps[1], "192.0.2.2")

    def add_picture(self):
        ingest((DOCS / "mock/images/1.jpg").read_bytes(), Metadata(), self.root, self.engine)

    async def test_peer_quota_survives_app_change_and_cannot_create_extra_targets(self):
        for i in range(11):
            client = (self.first, self.same)[i % 2]
            result = await client.post("auth/login", json={"user_id": 100 + i, "password": PASSWORD},
                                       headers={"X-Forwarded-For": f"198.51.100.{i + 1}"})
            assert result.status_code == (401 if i < 10 else 429)
        assert result.json()["error"]["code"] == "RATE_LIMITED"
        assert "no-store" in result.headers["cache-control"]
        with Session(self.engine) as db:
            keys = db.scalars(select(AuthThrottle.bucket_hash)).all()
            assert len(keys) == 11  # One peer, ten admitted targets.
            assert all(len(k) == 64 and "192.0.2.1" not in k for k in keys)
        assert (await self.other.post("auth/login", json={"user_id": 110, "password": PASSWORD})).status_code == 401

    async def test_concurrent_target_quota_is_atomic_and_recovery_stays_available(self):
        user = await signup(self.first)
        target = user["data"]["id"]
        responses = await asyncio.gather(*(client.post("auth/login", json={"user_id": target, "password": NEW})
                                           for client in [self.first, self.other] * 6))
        assert sorted(r.status_code for r in responses) == [401] * 10 + [429] * 2
        reset = {"user_id": target, "recovery_code": user["recovery_code"], "new_password": NEW}
        assert (await self.other.post("auth/reset-password", json=reset)).status_code == 200

    async def test_retry_after_counts_down_and_denials_do_not_extend_the_window(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with patch("app.services.rate_limits.datetime", wraps=datetime) as clock, \
                patch("app.api.accounts.CREDENTIALS", Limits(10, 1)):
            clock.now.return_value = start
            body = {"user_id": 100, "new_password": NEW, "recovery_code": "invalid"}
            assert (await self.first.post("auth/reset-password", json=body)).status_code == 401
            for seconds, retry in ((0, 60), (12.2, 48), (59.9, 1)):
                clock.now.return_value = start + timedelta(seconds=seconds)
                result = await self.other.post("auth/reset-password", json=body)
                assert result.status_code == 429 and result.headers["Retry-After"] == str(retry)
            clock.now.return_value = start + timedelta(seconds=60)
            assert (await self.other.post("auth/reset-password", json=body)).status_code == 401
            with Session(self.engine) as db:
                assert not db.scalar(select(AuthThrottle.bucket_hash).where(
                    AuthThrottle.expires_at <= start + timedelta(seconds=60)))

    async def test_member_limits_follow_account_and_block_before_changes(self):
        user = await signup(self.first)
        login = {"user_id": user["data"]["id"], "password": PASSWORD}
        assert (await self.other.post("auth/login", json=login)).status_code == 200
        with patch("app.api.accounts.CREDENTIALS", Limits(10, 1)):
            bad = {"current_password": NEW}
            good = {"current_password": PASSWORD}
            assert (await self.first.post("me/recovery-code", json=bad)).status_code == 401
            assert (await self.other.post("me/recovery-code", json=good)).status_code == 429
            assert (await self.first.put("me/password", json={**bad, "new_password": NEW})).status_code == 401
            assert (await self.other.put("me/password", json={**good, "new_password": NEW})).status_code == 429
            assert (await self.first.request("DELETE", "me", json=bad)).status_code == 401
            assert (await self.other.request("DELETE", "me", json=good)).status_code == 429
        assert (await self.first.get("me")).status_code == 200
        assert (await self.other.post("me/logout-all")).status_code == 200
        assert (await self.first.get("me")).status_code == 401

    async def test_votes_share_one_budget_across_verbs_pictures_and_sessions(self):
        self.add_picture()
        user = await signup(self.first)
        await signup(self.same)
        login = {"user_id": user["data"]["id"], "password": PASSWORD}
        assert (await self.other.post("auth/login", json=login)).status_code == 200
        with patch("app.api.routes.VOTES", Limits(5, 1)):
            assert (await self.first.put("memes/1/like")).status_code == 200
            assert (await self.other.delete("memes/1/like")).status_code == 429
            assert (await self.first.put("memes/2/like")).status_code == 429
            assert (await self.same.put("memes/1/like")).status_code == 200
        assert (await self.first.get("me/likes")).json()["total"] == 1
        assert (await self.first.get("memes/1")).json()["data"]["likes"] == 2

    async def test_search_stops_before_model_and_previews_remain_available(self):
        self.add_picture()
        with patch("app.api.routes.SEARCH", Limits(1)), patch("app.api.routes.SUGGESTIONS", Limits(1)), \
                patch("app.api.routes.ORIGINAL", Limits(1)):
            assert (await self.first.get("memes?ask=hello")).status_code == 200
            assert (await self.same.get("memes?q=bye&mode=hybrid")).status_code == 429
            assert (await self.first.get("memes")).status_code == 200
            assert (await self.first.get("suggestions?q=hello")).status_code == 200
            assert (await self.same.get("suggestions?q=bye")).status_code == 429
            self.model.assert_called_once_with("hello")
            self.model.suggest.assert_called_once_with("hello")
            assert (await self.first.get("memes/1/image")).status_code == 200
            assert (await self.same.get("memes/1/image?download=true&size=320")).status_code == 429
            for size in (320, 640):
                assert (await self.first.get(f"memes/1/image?size={size}")).status_code == 200

    async def test_peer_cleanup_is_bounded_and_skips_denied_or_renewed_windows(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with Session(self.engine) as db, db.begin():
            db.add_all(AuthThrottle(bucket_hash=f"{i:064x}", attempts=1, expires_at=start) for i in range(101))

        statements = []

        def record(conn, cursor, statement, parameters, context, executemany):
            if "auth_throttles" in statement:
                statements.append(statement)

        event.listen(self.engine, "after_cursor_execute", record)
        self.addCleanup(event.remove, self.engine, "after_cursor_execute", record)
        with patch("app.api.routes.SEARCH", Limits(1)), patch("app.services.rate_limits.datetime", wraps=datetime) as clock:
            clock.now.return_value = start
            assert (await self.first.get("memes?q=hello")).status_code == 200
            assert len(statements) == (1 if self.engine.dialect.name == "postgresql" else 2)
            with Session(self.engine) as db:
                assert len(db.scalars(select(AuthThrottle)).all()) == 2
            clock.now.return_value = start + timedelta(seconds=59)
            denied = await self.same.get("memes?q=hello")
            assert denied.status_code == 429 and denied.headers["Retry-After"] == "1"
            with Session(self.engine) as db:
                assert len(db.scalars(select(AuthThrottle)).all()) == 2
            clock.now.return_value = start + timedelta(seconds=60)
            assert (await self.same.get("memes?q=hello")).status_code == 200
            with Session(self.engine) as db:
                assert db.scalars(select(AuthThrottle.attempts)).one() == 1
            assert (await self.first.get("memes?q=hello")).status_code == 429

    async def test_concurrent_searches_share_one_peer_window(self):
        with patch("app.api.routes.SEARCH", Limits(3)):
            responses = await asyncio.gather(*(client.get("memes?ask=hello") for client in [self.first, self.same] * 4))
        assert sorted(result.status_code for result in responses) == [200] * 3 + [429] * 5
        assert self.model.call_count == 3

    async def test_registration_and_profile_are_separate_and_check_origin_first(self):
        with patch("app.api.accounts.REGISTER", Limits(1)), patch("app.api.accounts.PROFILE", Limits(1, 1)):
            denied = await self.first.post("auth/register", headers={"Origin": "https://untrusted.test"})
            assert denied.status_code == 403
            await signup(self.first)
            body = {"username": "新账号", "password": PASSWORD}
            assert (await self.same.post("auth/register", json=body)).status_code == 429
            assert (await self.first.patch("me", json={"username": "小蛙"})).status_code == 200
            assert (await self.first.patch("me", json={"username": "新蛙"})).status_code == 429
            assert (await self.first.get("me")).json()["data"]["username"] == "小蛙"
            assert (await self.first.post("auth/logout")).status_code == 200
