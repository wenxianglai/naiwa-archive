"""A cursor page must keep its rows and total on the same request snapshot."""
import asyncio
from threading import Event

from sqlalchemy import event

# The gallery guards app startup during collection. Import it before app.main.
from tests.cloud_support.gallery import (
    _APP_KEYS, gallery as gallery, local_postgres as local_postgres, project as project,
)
from app.main import create_app
from tests.auth_helpers import signup
from tests.test_live_api import client

VOTE = "memes/4/like"
TIMEOUT = 10


async def page(api, cursor=None):
    params = {"sort": "likes", "min_likes": "1", "limit": "1"}
    if cursor is not None:
        params["cursor"] = cursor
    response = await api.get("memes", params=params)
    assert response.status_code == 200
    return response.json()


async def unlike(api):
    response = await api.delete(VOTE)
    assert response.status_code == 200
    assert response.json()["data"] == {"id": 4, "likes": 0, "liked": False}


async def page_during_commit(engine, reader, writer, cursor):
    anchored, resume = Event(), Event()
    read_connection = write_connection = None

    def observe(conn, _, statement, parameters, context, executemany):
        nonlocal read_connection, write_connection
        sql = statement.lower()
        driver = conn.connection.driver_connection
        if read_connection is None and "count(" in sql and "from memes" in sql:
            read_connection = driver
        # By the next page SELECT, Archive.page has consumed the anchor and total.
        elif driver is read_connection and "from memes" in sql and not anchored.is_set():
            anchored.set()
            if not resume.wait(TIMEOUT):
                raise TimeoutError("writer did not release the cursor query")
        elif sql.startswith("delete from user_likes"):
            write_connection = driver

    event.listen(engine, "before_cursor_execute", observe)
    try:
        pending = asyncio.create_task(page(reader, cursor))
        try:
            assert await asyncio.to_thread(anchored.wait, TIMEOUT), "cursor anchor was not read"
            await unlike(writer)
            assert write_connection is not None and write_connection is not read_connection
        finally:
            resume.set()
            result = await pending
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    return result


async def exercise(root, engine):
    app = create_app(root, engine=engine)
    async with app.router.lifespan_context(app), client(app) as reader:
        await signup(reader)
        # The new member's only like puts 4 between 3 and 2 in the filtered ranking.
        assert (await reader.put(VOTE)).status_code == 200
        first = await page(reader)
        assert first["total"] == 3 and first["next_cursor"]
        assert [(row["id"], row["likes"]) for row in first["data"]] == [(3, 2)]
        cursor = first["next_cursor"]
        before = await page(reader, cursor)
        assert before["total"] == 3 and before["liked_ids"] == [4] and before["next_cursor"]
        assert [(row["id"], row["likes"]) for row in before["data"]] == [(4, 1)]
        last = await page(reader, before["next_cursor"])
        assert last["total"] == 3 and last["liked_ids"] == [] and last["next_cursor"] is None
        assert [(row["id"], row["likes"]) for row in last["data"]] == [(2, 1)]

        async with client(app, reader.cookies) as writer:
            assert await page_during_commit(engine, reader, writer, cursor) == before

        # A fresh request using the unchanged anchor must see 4 leave the result set.
        assert await page(reader, cursor) == {**last, "total": 2}


def test_cursor_page_snapshot(gallery, monkeypatch):
    for key in (*_APP_KEYS, "NAIWA_REQUIRE_RUNTIME_ROLE"):
        monkeypatch.delenv(key, raising=False)
    with gallery(seed=17, size=4) as (root, engine):
        if engine.name == "sqlite":
            # Only this temporary file needs a writer to commit during a read transaction.
            with engine.connect() as conn:
                assert conn.exec_driver_sql("PRAGMA journal_mode=WAL").scalar_one() == "wal"
        asyncio.run(asyncio.wait_for(exercise(root, engine), timeout=45))
