"""An old-password login cannot leave a live session after either password update."""
import asyncio
from functools import partial
from threading import Event
from time import monotonic
from unittest.mock import patch

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from tests.cloud_support.gallery import (
    _APP_KEYS, create_app, gallery as gallery, local_postgres as local_postgres, project as project,
)
from app.models import UserSession
from app.services import accounts
from tests.auth_helpers import NEW, PASSWORD, signup
from tests.test_live_api import client

TIMEOUT = 10


def sessions(db):
    rows = select(UserSession.token_hash, UserSession.user_id, UserSession.expires_at > func.now())
    return {token: (uid, active) for token, uid, active in db.execute(rows)}


def check_sessions(actual, cookie, *devices):
    expected = {accounts.digest(api.cookies[cookie]): (user["id"], True) for api, user in devices}
    # Keep cookie values and token hashes out of assertion diagnostics.
    matches = len(expected) == len(devices) and actual == expected
    assert matches, "stored sessions do not match the expected devices and accounts"


def wait_for_user_lock(conn, pid, read):
    deadline = monotonic() + TIMEOUT
    while monotonic() < deadline:
        if conn.exec_driver_sql("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", (pid,)).scalar_one():
            return
        if read.wait(0.01):
            break
    raise AssertionError("second request did not wait for the first request's account lock")


async def in_order(first, second):
    ready, locked, beginning, read = Event(), Event(), Event(), Event()
    first_done = Event()
    waiter = checkpoint = None
    start, lookup = accounts.begin_api_request, accounts.get_user

    def begin(db, *, write):
        nonlocal waiter
        if not write:
            # Leave the profile read's transaction and isolation level untouched.
            start(db, write=False)
            return
        conn = db.connection()
        if waiter is None:
            # Let the second writer finish its independent quota transaction before
            # the first can take SQLite's database-wide write lock.
            waiter = conn.connection.driver_connection
            ready.set()
            if not locked.wait(TIMEOUT):
                raise TimeoutError("first request did not lock the account")
            if conn.dialect.name == "sqlite":
                @event.listens_for(conn, "before_cursor_execute", once=True)
                def observe(_, cursor, sql, *args):
                    assert sql == "BEGIN IMMEDIATE"
                    beginning.set()
        else:
            assert conn.connection.driver_connection is not waiter
        start(db, write=write)

    def acquire(db, *args, **kwargs):
        nonlocal checkpoint
        user = lookup(db, *args, **kwargs)
        conn = db.connection()
        assert waiter is not None
        if conn.connection.driver_connection is waiter:
            read.set()
            # The first commit is visible here, before the second verifies credentials.
            checkpoint = sessions(db)
            # A login-first probe must finish GET /me before the update can revoke it.
            if not first_done.wait(TIMEOUT):
                raise TimeoutError("first request did not finish its checks")
        else:
            locked.set()
            if conn.dialect.name == "postgresql":
                wait_for_user_lock(conn, waiter.info.backend_pid, read)
            elif not beginning.wait(TIMEOUT):
                raise TimeoutError("second request did not start its write transaction")
        return user

    with patch.object(accounts, "begin_api_request", begin), patch.object(accounts, "get_user", acquire):
        pending = asyncio.create_task(second())
        try:
            assert await asyncio.to_thread(ready.wait, TIMEOUT)
            leading = await first()
            assert locked.is_set()
        finally:
            locked.set()
            first_done.set()
            trailing = await pending
    return leading, trailing, checkpoint


def rejected(response, code):
    assert response.status_code == 401 and response.json()["error"]["code"] == code
    sets_cookie = "set-cookie" in response.headers
    assert not sets_cookie


async def read_with_old_cookie(api, cookie):
    token = api.cookies[cookie]
    response = await api.get("me")
    sent = f"{cookie}={token}" in response.request.headers.get("cookie", "").split("; ")
    assert sent, "old session cookie was not sent"
    return response


async def replay(stale, cookie):
    for api in stale:
        rejected(await read_with_old_cookie(api, cookie), "AUTH_REQUIRED")


async def exercise(root, engine, method, first):
    app = create_app(root, engine=engine)
    async with app.router.lifespan_context(app), client(app) as owner, client(app) as device, client(app) as other:
        account = await signup(owner, username="原账号")
        user = account["data"]
        control = (await signup(other, username="对照账号"))["data"]
        cookie = app.state.session_cookie
        with Session(engine) as db:
            check_sessions(sessions(db), cookie, (owner, user), (other, control))

        # Update from a copy so the original cookie remains available for replay.
        async with client(app, owner.cookies) as actor:
            credentials = {"user_id": user["id"], "password": PASSWORD}
            login = partial(device.post, "auth/login", json=credentials)
            if method == "reset":
                update = partial(actor.post, "auth/reset-password", json={
                    "user_id": user["id"], "recovery_code": account["recovery_code"], "new_password": NEW,
                })
            else:
                update = partial(actor.put, "me/password", json={"current_password": PASSWORD, "new_password": NEW})
            if first == "login":
                async def login_and_read():
                    signed_in = await login()
                    assert signed_in.status_code == 200 and signed_in.json()["data"] == user
                    return await read_with_old_cookie(device, cookie)

                before, changed, between = await in_order(login_and_read, update)
                check_sessions(between, cookie, (owner, user), (device, user), (other, control))
                authenticated = before.status_code == 200 and before.json()["data"] == user
                assert authenticated, "new login could not read its own profile before the password update"
            else:
                changed, signed_in, between = await in_order(update, login)
                rejected(signed_in, "INVALID_CREDENTIALS")
                check_sessions(between, cookie, (other, control))
            assert changed.status_code == 200
            if method == "reset":
                profile = changed.json()["data"]
                assert profile == user
            else:
                assert changed.json() == {"ok": True}
            cleared = cookie not in actor.cookies
            assert cleared

        with Session(engine) as db:
            check_sessions(sessions(db), cookie, (other, control))
        stale = (owner, device) if first == "login" else (owner,)
        await replay(stale, cookie)
        rejected(await login(), "INVALID_CREDENTIALS")
        async with client(app) as fresh:
            retry = await fresh.post("auth/login", json={"user_id": user["id"], "password": NEW})
            assert retry.status_code == 200 and retry.json()["data"] == user
            await replay(stale, cookie)
            for api, expected in ((fresh, user), (other, control)):
                profile = await api.get("me")
                assert profile.status_code == 200 and profile.json()["data"] == expected
            with Session(engine) as db:
                check_sessions(sessions(db), cookie, (fresh, user), (other, control))


@pytest.mark.parametrize("method", ["reset", "change"])
@pytest.mark.parametrize("first", ["login", "update"])
def test_old_password_login_during_update(gallery, monkeypatch, method, first):
    for key in (*_APP_KEYS, "NAIWA_REQUIRE_RUNTIME_ROLE"):
        monkeypatch.delenv(key, raising=False)
    with gallery(seed=17, size=1) as (root, engine):
        asyncio.run(asyncio.wait_for(exercise(root, engine, method, first), timeout=45))
