"""Opposite votes from two sessions of one account must follow the commit order."""
import asyncio
from concurrent.futures import Future
from threading import Event
from unittest.mock import patch

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from tests.cloud_support.gallery import (
    _APP_KEYS, create_app, gallery as gallery, local_postgres as local_postgres, project as project,
)
from app import database
from app.api import routes
from app.models import ArchiveItem
from tests.auth_helpers import PASSWORD, signup
from tests.test_cloud_avatar_cleanup import wait_for_overlap
from tests.test_cloud_vote_recovery import LEGACY, PATH, TIMEOUT, check_votes
from tests.test_live_api import client


async def opposing_votes(a, b, first, second, owners):
    ready, flushed = Event(), Event()
    attempted: Future = Future()
    finished: Future = Future()
    writes: list[str] = []
    commits = {verb: Event() for verb in (first, second)}

    def begin(db, *, write):
        verb = first if ready.is_set() else second

        @event.listens_for(db, "after_flush", once=True)
        def observe_vote(session, _):
            conn = session.connection()
            check_votes(conn, owners[verb])
            writes.append(verb)
            if verb == first:
                flushed.set()
                wait_for_overlap(conn, attempted, finished)

        event.listen(db, "after_commit", lambda _: commits[verb].set(), once=True)
        if verb == first:
            database.begin_api_request(db, write=write)
            return

        # Park the second voter after its separate quota write. Otherwise SQLite
        # would serialize the quota transaction before the votes could overlap.
        conn = db.connection()
        driver = conn.connection.driver_connection
        ready.set()
        if not flushed.wait(TIMEOUT):
            raise TimeoutError("the first vote did not flush")
        if conn.dialect.name == "sqlite":
            def trace(sql):
                if not attempted.done():
                    attempted.set_result((driver, sql))

            driver.set_trace_callback(trace)
            try:
                database.begin_api_request(db, write=write)
            finally:
                driver.set_trace_callback(None)
        else:
            database.begin_api_request(db, write=write)
            attempted.set_result((driver, None))

    with patch.object(routes, "begin_api_request", begin):
        pending = asyncio.create_task(b.request(second, PATH))
        pending.add_done_callback(lambda _: finished.set_result(None))
        try:
            assert await asyncio.to_thread(ready.wait, TIMEOUT), "second voter did not get a connection"
            leading = await a.request(first, PATH)
            assert flushed.is_set() and attempted.done()
        finally:
            flushed.set()
            trailing = await pending

    # The initial and final states match. A rollback followed by a no-op would
    # give the same final count, so require two real writes and both commits.
    assert writes == [first, second]
    assert all(done.is_set() for done in commits.values())
    for response, verb in ((leading, first), (trailing, second)):
        assert response.status_code == 200
        assert response.json()["data"] == {"id": 1, "likes": LEGACY + len(owners[verb]), "liked": verb == "PUT"}


async def exercise(root, engine, first, second):
    app = create_app(root, engine=engine)
    async with app.router.lifespan_context(app), client(app) as a, client(app) as b, client(app) as control:
        owner = (await signup(a))["data"]["id"]
        login = await b.post("auth/login", json={"user_id": owner, "password": PASSWORD})
        assert login.status_code == 200 and login.json()["data"]["id"] == owner
        cookie = app.state.session_cookie
        distinct = a.cookies[cookie] != b.cookies[cookie]
        assert distinct
        other = (await signup(control))["data"]["id"]
        assert (await control.put(PATH)).status_code == 200
        if first == "DELETE":
            assert (await a.put(PATH)).status_code == 200
        owners = {"PUT": {owner, other}, "DELETE": {other}}
        with engine.connect() as conn:
            check_votes(conn, owners[second])

        await opposing_votes(a, b, first, second, owners)
        with engine.connect() as conn:
            check_votes(conn, owners[second])
        count = LEGACY + len(owners[second])
        for api, member in ((a, owner), (b, owner), (control, other)):
            ids = [1] if member in owners[second] else []
            detail = await api.get("memes/1")
            assert detail.status_code == 200
            assert detail.json()["data"]["likes"] == count and detail.json()["liked_ids"] == ids
            page = await api.get("me/likes")
            assert page.status_code == 200
            body = page.json()
            assert body["total"] == len(ids) and body["liked_ids"] == ids
            assert [(item["id"], item["likes"]) for item in body["data"]] == [(i, count) for i in ids]


@pytest.mark.parametrize("first,second", [("PUT", "DELETE"), ("DELETE", "PUT")])
def test_opposite_votes_on_two_sessions(gallery, monkeypatch, first, second):
    for key in (*_APP_KEYS, "NAIWA_REQUIRE_RUNTIME_ROLE"):
        monkeypatch.delenv(key, raising=False)
    with gallery(seed=17, size=1) as (root, engine):
        with Session(engine) as db, db.begin():
            item = db.get_one(ArchiveItem, 1)
            item.likes = item.legacy_likes = LEGACY
        asyncio.run(asyncio.wait_for(exercise(root, engine, first, second), timeout=45))
