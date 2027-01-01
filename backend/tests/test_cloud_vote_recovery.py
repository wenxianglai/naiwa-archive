"""A failed like transaction must stay invisible and leave retries safe."""
import asyncio
import os
from threading import Barrier, Event
from unittest.mock import patch

import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import database
from app.api import routes
from app.models import ArchiveItem, UserLike
from app.services.ingest import Metadata, ingest
from tests.auth_helpers import signup
from tests.cloud_support.gallery import (
    _APP_KEYS, create_app, local_postgres as local_postgres, project as project, verify_private_postgres,
)
from tests.stores import store
from tests.test_ingest import sample
from tests.test_live_api import client

PATH = "memes/1/like"
LEGACY = 7
TIMEOUT = 10


def check_votes(conn, owners):
    counts = conn.execute(select(ArchiveItem.legacy_likes, ArchiveItem.likes)).one()
    assert counts == (LEGACY, LEGACY + len(owners))
    links = conn.execute(select(UserLike.user_id, UserLike.meme_id).order_by(UserLike.user_id)).all()
    assert links == [(uid, 1) for uid in sorted(owners)]


async def fail_after_flush(engine, member, verb, before, during):
    flushed, release = Event(), Event()
    writer = None

    def abort(db, _):
        nonlocal writer
        # Both the counter and the link must have reached the DB before this fault.
        connection = db.connection()
        check_votes(connection, during)
        writer = connection.connection.driver_connection
        flushed.set()
        if not release.wait(TIMEOUT):
            raise TimeoutError("reader did not release the writer")
        raise SQLAlchemyError("synthetic vote failure")

    def inject(db, *, write):
        database.begin_api_request(db, write=write)
        if write:
            event.listen(db, "after_flush", abort, once=True)

    with patch.object(routes, "begin_api_request", inject):
        task = asyncio.create_task(member.request(verb, PATH))
        try:
            assert await asyncio.to_thread(flushed.wait, TIMEOUT)
            with engine.connect() as reader:
                assert writer is not None and reader.connection.driver_connection is not writer
                check_votes(reader, before)
            detail = await member.get("memes/1")
            assert detail.status_code == 200
            assert detail.json()["data"]["likes"] == LEGACY + len(before)
            assert detail.json()["liked_ids"] == ([1] if verb == "DELETE" else [])
        finally:
            release.set()
            failed = await task
    assert failed.status_code == 500 and "synthetic vote failure" not in failed.text
    assert failed.json()["error"]["code"] == "INTERNAL_ERROR"
    with engine.connect() as conn:
        check_votes(conn, before)


async def retry_together(verb, first, duplicate, other):
    members = (first, duplicate, other)
    ready = Barrier(len(members), timeout=TIMEOUT)
    connections = []

    def synchronize(db, *, write):
        # The quota transaction has already finished. Wait before BEGIN IMMEDIATE
        # or any row lock, so the first writer cannot strand the others.
        connections.append(db.connection().connection.driver_connection)
        ready.wait()
        database.begin_api_request(db, write=write)

    with patch.object(routes, "begin_api_request", synchronize):
        requests = [asyncio.create_task(api.request(verb, PATH)) for api in members]
        try:
            responses = await asyncio.gather(*requests)
        finally:
            # One request may fail before reaching the barrier. Release its peers
            # and finish their transactions before disposing the test engine.
            ready.abort()
            await asyncio.gather(*requests, return_exceptions=True)
    assert len({id(c) for c in connections}) == len(members)
    assert all(response.status_code == 200 for response in responses)
    results = [response.json()["data"] for response in responses]
    assert all(row["id"] == 1 and row["liked"] == (verb == "PUT") for row in results)
    # In request order (A, A, B), only the first account to vote can see the
    # intermediate count. A's duplicate can also arrive after B has voted.
    mid = LEGACY + 1
    final = LEGACY + 2 if verb == "PUT" else LEGACY
    assert tuple(row["likes"] for row in results) in {
        (mid, mid, final), (mid, final, final), (final, mid, final), (final, final, mid),
    }


async def exercise(root, engine, verb):
    app = create_app(root, engine=engine)
    async with app.router.lifespan_context(app), client(app) as first, client(app) as other:
        a = (await signup(first))["data"]["id"]
        b = (await signup(other))["data"]["id"]
        if verb == "DELETE":
            for member in (first, other):
                assert (await member.put(PATH)).status_code == 200
            before, during, after = {a, b}, {b}, set()
        else:
            before, during, after = set(), {a}, {a, b}
        await fail_after_flush(engine, first, verb, before, during)
        async with client(app, first.cookies) as duplicate:
            await retry_together(verb, first, duplicate, other)
        with engine.connect() as conn:
            check_votes(conn, after)
        expected_ids = [1] if after else []
        count = LEGACY + len(after)
        for member in (first, other):
            replay = await member.request(verb, PATH)
            assert replay.status_code == 200
            assert replay.json()["data"] == {"id": 1, "liked": verb == "PUT", "likes": count}
            page = await member.get("me/likes")
            assert page.status_code == 200
            body = page.json()
            assert body["total"] == len(expected_ids) and body["liked_ids"] == expected_ids
            assert [(row["id"], row["likes"]) for row in body["data"]] == [
                (item_id, count) for item_id in expected_ids
            ]
        with engine.connect() as conn:
            check_votes(conn, after)


@pytest.mark.parametrize("verb", ["PUT", "DELETE"])
def test_vote_rollback_and_concurrent_retries(project, request, monkeypatch, verb):
    for key in (*_APP_KEYS, "NAIWA_REQUIRE_RUNTIME_ROLE"):
        monkeypatch.delenv(key, raising=False)
    if os.getenv("NAIWA_TEST_POSTGRES") == "1":
        verify_private_postgres(request, monkeypatch)
    root = project / "media"
    with store(project / "db") as engine:
        assert ingest(sample(), Metadata(), root, engine).id == 1
        with Session(engine) as db, db.begin():
            item = db.get_one(ArchiveItem, 1)
            item.likes = item.legacy_likes = LEGACY
        asyncio.run(asyncio.wait_for(exercise(root, engine, verb), timeout=45))
