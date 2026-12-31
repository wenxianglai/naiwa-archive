"""An in-flight profile edit must respect a committed logout on all devices."""
import asyncio
from threading import Event
from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.orm import Session

# Import the guarded fixtures before app.main constructs its module-level app.
from tests.cloud_support.gallery import (
    _APP_KEYS, gallery as gallery, local_postgres as local_postgres, project as project,
)
from app.main import create_app
from app.models import User, UserSession
from app.services import accounts
from tests.auth_helpers import PASSWORD, signup
from tests.test_live_api import client

TIMEOUT = 10


def assert_revoked(response):
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_REQUIRED"


async def logout_during_edit(engine, editor, revoker):
    paused, release = Event(), Event()
    connections = []
    # Both gates are after the independent quota transaction. On PostgreSQL,
    # current() has read the session owner but hasn't locked the user yet.
    # SQLite serializes writers, so pause earlier, before BEGIN IMMEDIATE.
    hook = "get_user" if engine.name == "postgresql" else "begin_api_request"
    original = getattr(accounts, hook)

    def gate(db, *args, **kwargs):
        connections.append(db.connection().connection.driver_connection)
        if not paused.is_set():
            paused.set()
            if not release.wait(TIMEOUT):
                raise TimeoutError("logout did not release the edit")
        return original(db, *args, **kwargs)

    with patch.object(accounts, hook, gate):
        edit = asyncio.create_task(editor.patch("me", json={"username": "更改昵称"}))
        try:
            assert await asyncio.to_thread(paused.wait, TIMEOUT)
            logout = await asyncio.wait_for(revoker.post("me/logout-all"), timeout=TIMEOUT)
            assert logout.status_code == 200 and logout.json() == {"ok": True}
        finally:
            release.set()
            response = await edit
    first, second = connections
    assert first is not second
    assert_revoked(response)


async def exercise(root, engine):
    app = create_app(root, engine=engine)
    async with app.router.lifespan_context(app), client(app) as a, client(app) as b, client(app) as other:
        user = (await signup(a, username="原昵称"))["data"]
        owner = user["id"]
        login = await b.post("auth/login", json={"user_id": owner, "password": PASSWORD})
        assert login.status_code == 200 and login.json()["data"] == user
        control = (await signup(other, username="对照账号"))["data"]
        with Session(engine) as db:
            assert sorted(db.scalars(select(UserSession.user_id))) == sorted([owner, owner, control["id"]])

        # Keep both original cookie jars for replay, even when logout clears its own.
        async with client(app, a.cookies) as editor, client(app, b.cookies) as revoker:
            for device in (editor, revoker):
                profile = await device.get("me")
                assert profile.status_code == 200 and profile.json()["data"] == user
            name = app.state.session_cookie
            distinct = editor.cookies[name] != revoker.cookies[name]
            assert distinct
            await logout_during_edit(engine, editor, revoker)
        for device in (a, b):
            assert name in device.cookies
            assert_revoked(await device.get("me"))
        profile = await other.get("me")
        assert profile.status_code == 200 and profile.json()["data"] == control
        with Session(engine) as db:
            assert db.get_one(User, owner).username == user["username"]
            assert db.scalars(select(UserSession.user_id)).all() == [control["id"]]


def test_logout_all_revokes_in_flight_profile_edit(gallery, monkeypatch):
    for key in (*_APP_KEYS, "NAIWA_REQUIRE_RUNTIME_ROLE"):
        monkeypatch.delenv(key, raising=False)
    with gallery(seed=17, size=1) as (root, engine):
        asyncio.run(asyncio.wait_for(exercise(root, engine), timeout=45))
