"""Redis quota tests use a unique key prefix on the configured test server."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import AsyncExitStack
from datetime import timedelta
import os
from socket import socket
from time import monotonic, sleep
from uuid import uuid4

from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
import pytest
from redis import Redis
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import AuthThrottle
from app.production import configure_edge
from app.services.accounts import digest
from app.services.rate_limits import Limits, RedisThrottle
from tests.auth_helpers import NEW, PASSWORD, signup
from tests.stores import store

ORIGIN = "https://gallery.example"


@pytest.fixture
def quota_redis(monkeypatch):
    url = os.environ.get("NAIWA_TEST_REDIS_URL")
    if not url:
        pytest.skip("Set NAIWA_TEST_REDIS_URL to run real Redis integration tests")
    prefix = f"naiwa:test:throttle:{uuid4().hex}"
    monkeypatch.setenv("NAIWA_REDIS_KEY_PREFIX", prefix)
    with Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2) as client:
        client.ping()
        try:
            yield url, prefix, client
        finally:
            keys = list(client.scan_iter(match=f"{prefix}:*"))
            if keys:
                client.delete(*keys)


def test_atomic_charge_keeps_the_expiry_and_redis_reclaims_buckets(quota_redis, monkeypatch):
    url, prefix, client = quota_redis
    first = RedisThrottle(url, prefix)
    second = RedisThrottle(url, prefix)
    try:
        bucket = digest("test:peer:192.0.2.1")
        key = f"{prefix}:{bucket}"
        with ThreadPoolExecutor(max_workers=8) as pool:
            waits = list(pool.map(lambda throttle: throttle.consume(bucket, 3), [first, second] * 8))
        assert waits.count(0) == 3
        assert all(0 <= wait <= 60 for wait in waits)
        assert client.get(key) == b"3"
        assert 0 < client.pttl(key) <= 60_000

        assert client.pexpire(key, 15_000)
        assert 1 <= second.consume(bucket, 3) <= 15
        assert client.get(key) == b"3"
        assert 0 < client.pttl(key) <= 15_000

        monkeypatch.setattr("app.services.rate_limits.WINDOW", timedelta(milliseconds=200))
        expiring_bucket = digest("test:peer:192.0.2.2")
        expiring_key = f"{prefix}:{expiring_bucket}"
        assert first.consume(expiring_bucket, 1) == 0
        assert 0 < client.pttl(expiring_key) <= 200
        deadline = monotonic() + 2
        while client.exists(expiring_key) and monotonic() < deadline:
            sleep(0.02)
        assert not client.exists(expiring_key)
        assert second.consume(expiring_bucket, 1) == 0
        assert client.get(expiring_key) == b"1"
    finally:
        first.close()
        second.close()


def test_api_shares_peer_and_account_quotas_without_sql_throttle_queries(tmp_path, quota_redis, monkeypatch):
    url, prefix, redis = quota_redis
    monkeypatch.setenv("NAIWA_ORIGINS", ORIGIN)
    monkeypatch.setenv("NAIWA_REDIS_URL", url)
    monkeypatch.setattr("app.api.routes.SEARCH", Limits(2))
    monkeypatch.setattr("app.api.accounts.CREDENTIALS", Limits(3, 2))
    monkeypatch.setattr("app.api.accounts.PROFILE", Limits(10, 1))

    with store(tmp_path) as engine:
        throttle_queries = []

        @event.listens_for(engine, "before_cursor_execute")
        def record(conn, cursor, statement, parameters, context, many):
            if "auth_throttles" in statement:
                throttle_queries.append(statement)

        async def exercise():
            apps = [create_app(tmp_path, engine=db) for db in (engine, engine.execution_options())]
            async with AsyncExitStack() as stack:
                for app in apps:
                    await stack.enter_async_context(app.router.lifespan_context(app))

                async def client(app, host):
                    return await stack.enter_async_context(AsyncClient(
                        transport=ASGITransport(app=app, client=(host, 1234)),
                        base_url=f"{ORIGIN}/api/v1/", headers={"Origin": ORIGIN},
                    ))

                first = await client(apps[0], "192.0.2.1")
                same_peer = await client(apps[1], "192.0.2.1")
                other_peer = await client(apps[1], "192.0.2.2")
                searches = await asyncio.gather(*(caller.get("memes?q=frog")
                                                  for caller in [first, same_peer] * 4))
                assert sorted(response.status_code for response in searches) == [200] * 2 + [429] * 6
                for response in searches:
                    if response.status_code == 429:
                        assert response.json()["error"]["code"] == "RATE_LIMITED"
                        assert 1 <= int(response.headers["Retry-After"]) <= 60
                assert (await other_peer.get("memes?q=frog")).status_code == 200
                assert (await same_peer.get("memes")).status_code == 200

                account = await signup(first)
                user_id = account["data"]["id"]
                response = await other_peer.post("auth/login", json={"user_id": user_id, "password": PASSWORD})
                assert response.status_code == 200
                assert (await first.patch("me", json={"username": "小蛙"})).status_code == 200
                assert (await other_peer.patch("me", json={"username": "新蛙"})).status_code == 429
                assert (await other_peer.get("me")).json()["data"]["username"] == "小蛙"

                wrong_password = {"user_id": user_id, "password": NEW}
                responses = await asyncio.gather(*(caller.post("auth/login", json=wrong_password)
                                                   for caller in [first, other_peer]))
                assert sorted(response.status_code for response in responses) == [401, 429]
                for unknown_id in (1001, 1002):
                    bad_login = {"user_id": unknown_id, "password": PASSWORD}
                    assert (await same_peer.post("auth/login", json=bad_login)).status_code == 401
                ignored = {"user_id": 1003, "password": PASSWORD}
                blocked = await same_peer.post("auth/login", json=ignored, headers={"X-Forwarded-For": "198.51.100.1"})
                assert blocked.status_code == 429
                for unknown_id in (1001, 1002):
                    bucket = digest(f"POST:/api/v1/auth/login:target:{unknown_id}")
                    assert redis.get(f"{prefix}:{bucket}") == b"1"
                blocked_bucket = digest("POST:/api/v1/auth/login:target:1003")
                assert not redis.exists(f"{prefix}:{blocked_bucket}")

        try:
            asyncio.run(exercise())
        finally:
            event.remove(engine, "before_cursor_execute", record)
        assert not throttle_queries
        with Session(engine) as db:
            assert db.scalar(select(func.count()).select_from(AuthThrottle)) == 0


def test_redis_unavailable_fails_closed_and_marks_not_ready(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIWA_ORIGINS", ORIGIN)
    monkeypatch.setattr("app.production.revision", lambda engine: "a" * 32)
    key = "x" * 48
    with socket() as offline, store(tmp_path) as engine:
        offline.bind(("127.0.0.1", 0))  # Reserve a port without accepting connections.
        port = offline.getsockname()[1]
        app = create_app(tmp_path, engine=engine, redis_url=f"redis://127.0.0.1:{port}")
        configure_edge(app, key)
        headers = {"X-Naiwa-Origin": key, "X-Naiwa-IP": "192.0.2.1"}
        with TestClient(app, base_url="http://internal", headers=headers) as client:
            assert client.get("/healthz").status_code == 200
            assert client.get("/readyz").status_code == 503
            assert client.get("/api/v1/memes").status_code == 200
            response = client.get("/api/v1/memes?q=frog")
            assert response.status_code == 503
            assert response.json()["error"]["code"] == "INTERNAL_ERROR"
            assert "no-store" in response.headers["Cache-Control"]
        with Session(engine) as db:
            assert db.scalar(select(func.count()).select_from(AuthThrottle)) == 0
