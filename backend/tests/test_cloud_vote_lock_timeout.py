"""Vote writers must wait for the archive lock before taking any row lock."""
import asyncio

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from tests.cloud_support.gallery import (
    _APP_KEYS, create_app, gallery as gallery, local_postgres as local_postgres, project as project,
)
from app.models import ArchiveItem, User, UserLike, UserSession
from app.services.ingest import lock_writes
from tests.auth_helpers import PASSWORD, signup
from tests.test_live_api import client

VOTE = "memes/1/like"


def check_state(engine, voters, members):
    with Session(engine) as db:
        assert db.get_one(ArchiveItem, 1).likes == len(voters)
        assert db.execute(select(UserLike.user_id, UserLike.meme_id).order_by(UserLike.user_id)).all() == [
            (uid, 1) for uid in sorted(voters)
        ]
        assert sorted(db.scalars(select(UserSession.user_id))) == sorted(members)


async def under_lock(engine, clients, members):
    adding, undoing, leaving = clients
    _, b, c = members
    errors = []
    requests = []

    def capture(ctx):
        # A statement timeout, an unrelated database error or waiting on a row
        # first would also return HTTP 500. Record the actual cause, without values.
        errors.append((getattr(ctx.original_exception, "sqlstate", None),
                       "pg_advisory_xact_lock_shared" in (ctx.statement or "").lower(),
                       ctx.connection.connection.driver_connection))

    event.listen(engine, "handle_error", capture)
    try:
        with Session(engine) as holder, holder.begin():
            lock_writes(holder)
            for uid in members:
                holder.get_one(User, uid, with_for_update=True)
            holder.get_one(ArchiveItem, 1, with_for_update=True)
            blocker = holder.connection().connection.driver_connection
            requests = [
                asyncio.create_task(adding.put(VOTE)),
                asyncio.create_task(undoing.delete(VOTE)),
                asyncio.create_task(leaving.request("DELETE", "me", json={"current_password": PASSWORD})),
            ]
            _, pending = await asyncio.wait(requests, timeout=10)
            assert not pending, "API writes did not time out while the lock was held"
            for task in requests:
                response = task.result()
                assert response.status_code == 500 and "set-cookie" not in response.headers
                assert response.json() == {"error": {"code": "INTERNAL_ERROR", "message": "服务暂时不可用"}}
            assert len(errors) == len(requests)
            for sqlstate, shared_lock, connection in errors:
                assert sqlstate == "55P03"
                assert shared_lock, "a writer tried to lock a row before the archive"
                assert connection is not blocker

            check_state(engine, {b, c}, members)
            for api, liked in ((adding, []), (undoing, [1]), (leaving, [1])):
                detail = await api.get("memes/1")
                assert detail.status_code == 200
                assert detail.json()["data"]["likes"] == 2 and detail.json()["liked_ids"] == liked
    finally:
        # Release the blocker before draining workers, even if lock_timeout regresses.
        try:
            await asyncio.gather(*requests, return_exceptions=True)
        finally:
            event.remove(engine, "handle_error", capture)


async def exercise(root, engine):
    app = create_app(root, engine=engine)
    async with app.router.lifespan_context(app), client(app) as adding, client(app) as undoing, client(app) as leaving:
        clients = (adding, undoing, leaving)
        members = [(await signup(api))["data"]["id"] for api in clients]
        a, b, c = members
        for api in (undoing, leaving):
            assert (await api.put(VOTE)).status_code == 200
        await under_lock(engine, clients, members)

        # Retry with the original cookies and verify whose vote survived.
        added = await adding.put(VOTE)
        assert added.status_code == 200 and added.json()["data"] == {"id": 1, "likes": 3, "liked": True}
        check_state(engine, {a, b, c}, members)
        undone = await undoing.delete(VOTE)
        assert undone.status_code == 200 and undone.json()["data"] == {"id": 1, "likes": 2, "liked": False}
        check_state(engine, {a, c}, members)
        removed = await leaving.request("DELETE", "me", json={"current_password": PASSWORD})
        assert removed.status_code == 200 and removed.json() == {"ok": True}
        # A replay must not repair a vote that account deletion incorrectly removed.
        check_state(engine, {a}, {a, b})
        with Session(engine) as db:
            assert db.get_one(User, c).deleted_at is not None
        again = await adding.put(VOTE)
        assert again.status_code == 200 and again.json()["data"] == {"id": 1, "likes": 1, "liked": True}
        check_state(engine, {a}, {a, b})


def test_postgres_vote_writers_wait_for_archive_lock(gallery, local_postgres, monkeypatch):
    for key in (*_APP_KEYS, "NAIWA_REQUIRE_RUNTIME_ROLE"):
        monkeypatch.delenv(key, raising=False)
    with gallery(seed=29, size=1) as (root, engine):
        asyncio.run(asyncio.wait_for(exercise(root, engine), timeout=45))
