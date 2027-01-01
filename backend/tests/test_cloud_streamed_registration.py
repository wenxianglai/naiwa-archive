"""Registration must wait for the end of a streamed body before charging or writing."""
import asyncio
import json

import pytest
from sqlalchemy import select

from tests.cloud_support.gallery import (
    _APP_KEYS, create_app, gallery as gallery, local_postgres as local_postgres, project as project,
)
from app.models import AuthThrottle, User, UserSession
from tests.auth_helpers import PASSWORD
from tests.test_live_api import client

LIMIT = 32 * 1024
NAME = "晚安青蛙"


def state(engine):
    with engine.connect() as conn:
        return (
            set(conn.scalars(select(User.id))),
            conn.scalars(select(UserSession.user_id)).all(),
            conn.scalars(select(AuthThrottle.attempts)).all(),
        )


async def exercise(root, engine):
    app = create_app(root, engine=engine)
    payload = json.dumps({"username": NAME, "password": PASSWORD}, ensure_ascii=False).encode()
    body = payload.ljust(LIMIT)
    split = body.index(NAME.encode()) + 1
    assert len(body) == LIMIT
    async with app.router.lifespan_context(app), client(app) as api:
        before = state(engine)
        assert before[1:] == ([], [])

        async def chunks(*, pause=None, extra=False):
            # Split a UTF-8 character. Both chunks together are already valid JSON.
            yield body[:split]
            yield body[split:]
            if pause is not None:
                pause.set()
                await asyncio.Event().wait()
            if extra:
                yield b" "

        async def send(*, pause=None, extra=False):
            return await api.post("auth/register", headers={"Content-Type": "application/json"},
                                  content=chunks(pause=pause, extra=extra))

        # httpx sets more_body until the iterator ends. Cancel while it awaits the last chunk.
        paused = asyncio.Event()
        task = asyncio.create_task(send(pause=paused))
        try:
            await asyncio.wait_for(paused.wait(), timeout=5)
            assert state(engine) == before
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert state(engine) == before and not api.cookies

        oversized = await send(extra=True)
        assert oversized.status_code == 413
        assert oversized.json() == {
            "error": {"code": "INVALID_ARGUMENT", "message": "请求体不能超过 32 KiB"}
        }
        assert oversized.headers["cache-control"] == "private, no-store"
        assert "set-cookie" not in oversized.headers and not api.cookies
        assert state(engine) == before

        complete = await send()
        assert complete.status_code == 200
        profile = complete.json()["data"]
        assert profile["username"] == NAME
        uid = profile["id"]
        assert uid not in before[0]
        assert state(engine) == (before[0] | {uid}, [uid], [1])
        me = await api.get("me")
        assert me.status_code == 200 and me.json()["data"] == profile


def test_only_a_complete_registration_spends_quota(gallery, monkeypatch):
    for key in (*_APP_KEYS, "NAIWA_REQUIRE_RUNTIME_ROLE"):
        monkeypatch.delenv(key, raising=False)
    with gallery(seed=17, size=1) as (root, engine):
        asyncio.run(asyncio.wait_for(exercise(root, engine), timeout=30))
