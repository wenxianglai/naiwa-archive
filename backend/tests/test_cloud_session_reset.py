"""A failed password reset must leave the recovery code and both devices usable."""
import asyncio
from contextlib import contextmanager
import json
import logging
from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from tests.cloud_support.gallery import (
    _APP_KEYS, create_app, gallery as gallery, local_postgres as local_postgres, project as project,
)
from app.models import User, UserSession
from app.production import configure_edge
from app.services import accounts
from tests.auth_helpers import NEW, PASSWORD, USERNAME, signup
from tests.test_live_api import client

RESET = "auth/reset-password"
EDGE_HEADERS = {
    "Origin": "https://archive.example",
    "X-Naiwa-Origin": "test-only" * 5,
    "X-Naiwa-IP": "192.0.2.17",
    "X-Naiwa-Verified": "1",
}


async def fail_reset(api, engine, body, cookie, caplog, capsys):
    credentials = select(User.password_hash, User.recovery_code_hash).where(User.id == body["user_id"])
    sessions = select(UserSession.user_id).where(UserSession.user_id == body["user_id"])
    with engine.connect() as conn:
        before = conn.execute(credentials).one()
        assert len(conn.scalars(sessions).all()) == 2

    transaction = accounts.transaction
    rotate_recovery = accounts.rotate_recovery
    statement, bound, driver = "reset-probe-sql", "reset-probe-value", "reset-probe-driver"
    private = [statement, bound, driver, USERNAME, body["new_password"], body["recovery_code"], cookie, *before]
    private.extend((EDGE_HEADERS["X-Naiwa-Origin"], EDGE_HEADERS["X-Naiwa-IP"]))
    injected = False
    pending_code: str | None = None

    def capture_rotation(user):
        nonlocal pending_code
        result = rotate_recovery(user)
        pending_code = result.recovery_code
        return result

    @contextmanager
    def abort(request, *, write=True):
        nonlocal injected
        with transaction(request, write=write) as db:
            yield db
            if not write:
                return
            # The session lookup can autoflush the password before the recovery
            # code changes. Fail only after both writes and the session deletes.
            db.flush()
            staged = db.execute(credentials).one()
            assert all(new and new != old for new, old in zip(staged, before, strict=True))
            assert db.scalar(sessions) is None
            private.extend(staged)
            injected = True
            raise OperationalError(statement, {"probe": bound}, RuntimeError(driver))

    caplog.clear()
    capsys.readouterr()
    app_logger = logging.getLogger("app")
    with (
        patch.object(accounts, "transaction", abort),
        patch.object(accounts, "rotate_recovery", capture_rotation),
        # Capture leaked values for the assertion without echoing them in pytest's failure report.
        patch.object(app_logger, "handlers", [*app_logger.handlers, caplog.handler]),
        patch.object(app_logger, "propagate", False),
        caplog.at_level(logging.DEBUG, logger="app"),
    ):
        failed = await api.post(RESET, json=body)
    assert injected
    assert pending_code is not None
    private.append(pending_code)

    # Check for secrets before pytest can display a response or event mismatch.
    captured = capsys.readouterr()
    formatter = logging.Formatter()
    logs = (formatter.format(r) for r in caplog.records if r.name.partition(".")[0] == "app")
    output = "\n".join((failed.text, *failed.headers.values(), captured.out, captured.err, *logs))
    assert all(value not in output for value in private)

    assert failed.status_code == 500 and "set-cookie" not in failed.headers
    assert failed.headers["cache-control"] == "private, no-store"
    assert failed.json() == {"error": {"code": "INTERNAL_ERROR", "message": "服务暂时不可用"}}

    # The edge middleware emits JSON to stdout outside Python's logging handlers.
    event = json.loads(captured.out)
    duration = event.pop("ms")
    assert type(duration) is int and duration >= 0
    assert event == {"event": "http", "route": "/api/v1/auth/reset-password", "method": "POST", "status": 500}

    with engine.connect() as conn:
        # Keep hashes out of pytest's comparison output.
        restored = conn.execute(credentials).one() == before
        assert restored


async def exercise(root, engine, caplog, capsys):
    app = create_app(root, engine=engine)
    configure_edge(app, EDGE_HEADERS["X-Naiwa-Origin"])
    name = app.state.session_cookie
    async with app.router.lifespan_context(app), client(app) as first, client(app) as second, client(app) as other:
        for device in (first, second, other):
            device.headers.update(EDGE_HEADERS)
        account = await signup(first)
        profile = account["data"]
        login = {"user_id": profile["id"], "password": PASSWORD}
        signed_in = await second.post("auth/login", json=login)
        assert signed_in.status_code == 200 and signed_in.json()["data"] == profile
        distinct_sessions = first.cookies[name] != second.cookies[name]
        assert distinct_sessions
        control = (await signup(other, username="对照账号"))["data"]
        reset = {"user_id": profile["id"], "recovery_code": account["recovery_code"], "new_password": NEW}

        # Keep the first device's cookie for replay even if the retry clears its copy.
        async with client(app, first.cookies) as requester:
            requester.headers.update(EDGE_HEADERS)
            await fail_reset(requester, engine, reset, first.cookies[name], caplog, capsys)
            for device in (requester, second):
                me = await device.get("me")
                assert me.status_code == 200 and me.json()["data"] == profile

            retry = await requester.post(RESET, json=reset)
            assert retry.status_code == 200 and retry.json()["data"] == profile
            rotated = retry.json()["recovery_code"]
            assert rotated and rotated != reset["recovery_code"]
            assert name not in requester.cookies

        for device in (first, second):
            assert name in device.cookies
            revoked = await device.get("me")
            assert revoked.status_code == 401 and revoked.json()["error"]["code"] == "AUTH_REQUIRED"
        unaffected = await other.get("me")
        assert unaffected.status_code == 200 and unaffected.json()["data"] == control
        used = await first.post(RESET, json=reset)
        assert used.status_code == 401 and used.json()["error"]["code"] == "INVALID_RECOVERY"
        old = await first.post("auth/login", json=login)
        assert old.status_code == 401 and old.json()["error"]["code"] == "INVALID_CREDENTIALS"
        fresh = await first.post("auth/login", json={**login, "password": NEW})
        assert fresh.status_code == 200 and fresh.json()["data"] == profile


def test_password_reset_rolls_back_without_consuming_recovery_code(gallery, monkeypatch, caplog, capsys):
    for key in (*_APP_KEYS, "NAIWA_REQUIRE_RUNTIME_ROLE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NAIWA_ORIGINS", EDGE_HEADERS["Origin"])
    with gallery(seed=17, size=1) as (root, engine):
        asyncio.run(asyncio.wait_for(exercise(root, engine, caplog, capsys), timeout=45))
