"""Deleting one voter must preserve a concurrent like on the same picture."""
import asyncio
from threading import Event
from time import monotonic
from unittest.mock import patch

from sqlalchemy import event, select
from sqlalchemy.orm import Session

# Guard app startup before test_live_api imports app.main.
from tests.cloud_support.gallery import (
    _APP_KEYS, create_app, gallery as gallery, local_postgres as local_postgres, project as project,
)
from app import database
from app.models import ArchiveItem, User, UserLike, UserSession
from app.services import accounts
from app.services.archive import Archive
from tests.auth_helpers import PASSWORD, signup
from tests.test_live_api import client

PATH = "memes/1/like"
LEGACY = 7
TIMEOUT = 10


def wait_for_blocked_delete(conn, pid, finished):
    deadline = monotonic() + TIMEOUT
    while monotonic() < deadline:
        if conn.exec_driver_sql("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", (pid,)).scalar_one():
            return
        if finished.wait(0.01):
            break
    raise AssertionError("deletion did not wait for the picture lock held by the voter")


async def delete_during_like(owner, voter):
    ready, pending, beginning, finished = Event(), Event(), Event(), Event()
    deleting = None
    set_like = Archive.set_like

    def begin_delete(db, *, write):
        nonlocal deleting
        # Finish the separate quota write before the voter can take SQLite's writer lock.
        conn = db.connection()
        deleting = conn.connection.driver_connection
        ready.set()
        if not pending.wait(TIMEOUT):
            raise TimeoutError("like did not reach its commit boundary")
        if conn.dialect.name == "sqlite":
            # SQLite serializes writers at BEGIN IMMEDIATE, before any picture read.
            @event.listens_for(conn, "before_cursor_execute", once=True)
            def observe(_, cursor, sql, *args):
                beginning.set()
                assert sql == "BEGIN IMMEDIATE"
        database.begin_api_request(db, write=write)

    def hold_like(store, item_id, liked):
        result = set_like(store, item_id, liked)
        conn = store.db.connection()
        assert deleting is not None and conn.connection.driver_connection is not deleting
        # The increment is still unflushed. A stale read here could lose it on deletion.
        pending.set()
        if conn.dialect.name == "postgresql":
            wait_for_blocked_delete(conn, deleting.info.backend_pid, finished)
        elif not beginning.wait(TIMEOUT):
            raise TimeoutError("deletion did not start its SQLite write")
        return result

    with patch.object(accounts, "begin_api_request", begin_delete), patch.object(Archive, "set_like", hold_like):
        removal = asyncio.create_task(owner.request("DELETE", "me", json={"current_password": PASSWORD}))
        removal.add_done_callback(lambda _: finished.set())
        try:
            assert await asyncio.to_thread(ready.wait, TIMEOUT), "deletion did not acquire a connection"
            vote = await voter.put(PATH)
            assert pending.is_set(), "vote bypassed the commit gate"
        finally:
            pending.set()
            deleted = await removal
    assert vote.status_code == 200
    assert vote.json()["data"] == {"id": 1, "liked": True, "likes": LEGACY + 3}
    assert deleted.status_code == 200 and deleted.json() == {"ok": True}


def check_state(engine, voters, sessions):
    with Session(engine) as db:
        item = db.get_one(ArchiveItem, 1)
        assert (item.legacy_likes, item.likes) == (LEGACY, LEGACY + len(voters))
        links = db.execute(select(UserLike.user_id, UserLike.meme_id).order_by(UserLike.user_id)).all()
        assert links == [(uid, 1) for uid in sorted(voters)]
        assert sorted(db.scalars(select(UserSession.user_id))) == sorted(sessions)


async def exercise(root, engine):
    app = create_app(root, engine=engine)
    async with app.router.lifespan_context(app), client(app) as owner, client(app) as voter, client(app) as control:
        a, b, c = [(await signup(api))["data"]["id"] for api in (owner, voter, control)]
        for member in (owner, control):
            assert (await member.put(PATH)).status_code == 200
        check_state(engine, [a, c], [a, b, c])

        # Retain the original cookie for replay after the deleting client clears its copy.
        async with client(app, owner.cookies) as revoker:
            await delete_during_like(revoker, voter)
        check_state(engine, [b, c], [b, c])
        with Session(engine) as db:
            assert db.get_one(User, a).deleted_at is not None

        assert app.state.session_cookie in owner.cookies
        replay = await owner.put(PATH)
        assert replay.status_code == 401 and replay.json()["error"]["code"] == "AUTH_REQUIRED"
        retry = await voter.put(PATH)
        assert retry.status_code == 200
        assert retry.json()["data"] == {"id": 1, "liked": True, "likes": LEGACY + 2}
        detail = await control.get("memes/1")
        assert detail.status_code == 200 and detail.json()["liked_ids"] == [1]
        assert detail.json()["data"]["likes"] == LEGACY + 2
        check_state(engine, [b, c], [b, c])


def test_account_deletion_preserves_concurrent_like(gallery, monkeypatch):
    for key in (*_APP_KEYS, "NAIWA_REQUIRE_RUNTIME_ROLE"):
        monkeypatch.delenv(key, raising=False)
    with gallery(seed=17, size=1) as (root, engine):
        with Session(engine) as db, db.begin():
            item = db.get_one(ArchiveItem, 1)
            item.likes = item.legacy_likes = LEGACY
        asyncio.run(asyncio.wait_for(exercise(root, engine), timeout=45))
