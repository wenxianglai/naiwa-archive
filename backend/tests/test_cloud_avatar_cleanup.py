"""A concurrent cleanup must keep the avatar selected by the upload transaction."""
import asyncio
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from io import BytesIO
from time import monotonic
from unittest.mock import patch

from PIL import Image
import pytest
from sqlalchemy import event, select

from tests.cloud_support.gallery import (
    _APP_KEYS, create_app, gallery as gallery, local_postgres as local_postgres, project as project,
)
from app.models import User
from app.services import accounts
from tests.auth_helpers import signup
from tests.test_live_api import client

TIMEOUT = 10
OLD, NEW = (180, 70, 40), (15, 60, 200)


async def upload(api, color):
    data = BytesIO()
    with Image.new("RGB", (24, 24), color) as image:
        image.save(data, "PNG")
    return await api.put("me/avatar", content=data.getvalue(), headers={"Content-Type": "application/octet-stream"})


def check_png(raw, color):
    with Image.open(BytesIO(raw), formats=("PNG",)) as image:
        assert image.size == (256, 256)
        assert image.convert("RGB").getcolors() == [(256 * 256, color)]


def wait_for_overlap(writer, attempted, cleanup):
    other, statement = attempted.result(timeout=TIMEOUT)
    assert other is not writer.connection.driver_connection
    if writer.dialect.name == "sqlite":
        # SQLite serializes writers. Observe the second BEGIN while the first is open.
        assert statement == "BEGIN IMMEDIATE"
        return

    # PostgreSQL must actually block on this uploader, before the API lock timeout.
    deadline = monotonic() + TIMEOUT
    while not cleanup.done() and monotonic() < deadline:
        if writer.exec_driver_sql("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))",
                                  (other.info.backend_pid,)).scalar_one():
            return
        wait([cleanup], timeout=0.01)
    raise AssertionError("cleanup did not wait for the uploading account")


async def replace(api, root, engine, owner, old, rollback):
    transaction = accounts.transaction
    attempted: Future = Future()
    folder = old.parent

    def observe(conn, cursor, statement, *args):
        attempted.set_result((conn.connection.driver_connection, statement))

    @contextmanager
    def overlap(request, *, write=True):
        cleanup = None
        try:
            with transaction(request, write=write) as db:
                yield db
                if not write:
                    return
                # Inspect the files without triggering autoflush. An early UPDATE
                # would hide a missing user lock between saving the PNG and commit.
                new, = set(folder.glob("*.png")) - {old}
                files = {old, old.with_suffix(".pending"), new, new.with_suffix(".upload-pending")}
                assert set(folder.iterdir()) == files
                check_png(old.read_bytes(), OLD)
                check_png(new.read_bytes(), NEW)
                event.listen(engine, "before_cursor_execute", observe, once=True)
                cleanup = pool.submit(accounts.retry_avatar_cleanup, root, engine)
                wait_for_overlap(db.connection(), attempted, cleanup)
                assert set(folder.iterdir()) == files
                if rollback:
                    raise RuntimeError("synthetic avatar rollback")
        finally:
            if cleanup is not None:
                cleanup.result(timeout=TIMEOUT)
        # Check the worker's result before the uploader itself calls finish_avatar.
        assert list(folder.iterdir()) == [new]

    try:
        with ThreadPoolExecutor(max_workers=1) as pool, patch.object(accounts, "transaction", overlap):
            if rollback:
                with pytest.raises(RuntimeError, match="synthetic avatar rollback"):
                    await upload(api, NEW)
                return old
            result = await upload(api, NEW)
            assert attempted.done(), "upload bypassed the cleanup gate"
            assert result.status_code == 200
            version = result.json()["data"]["custom_avatar"]
            return folder / f"{owner}-{version}.png"
    finally:
        if event.contains(engine, "before_cursor_execute", observe):
            event.remove(engine, "before_cursor_execute", observe)


async def exercise(root, engine, rollback):
    app = create_app(root, engine=engine)
    async with app.router.lifespan_context(app), client(app) as api:
        owner = (await signup(api))["data"]["id"]
        result = await upload(api, OLD)
        assert result.status_code == 200
        folder = root / "user_avatars"
        old = folder / f"{owner}-{result.json()['data']['custom_avatar']}.png"
        assert list(folder.iterdir()) == [old]
        expected = await replace(api, root, engine, owner, old, rollback)
        assert list(folder.iterdir()) == [expected]
        with engine.connect() as conn:
            version = conn.scalar(select(User.custom_avatar).where(User.id == owner))
            assert expected.name == f"{owner}-{version}.png"
        response = await api.get("me/avatar")
        assert response.status_code == 200 and response.content == expected.read_bytes()
        check_png(response.content, OLD if rollback else NEW)


@pytest.mark.parametrize("rollback", [False, True], ids=["commit", "rollback"])
def test_cleanup_during_avatar_replacement(gallery, monkeypatch, rollback):
    for key in (*_APP_KEYS, "NAIWA_REQUIRE_RUNTIME_ROLE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NAIWA_ALLOW_CUSTOM_AVATAR", "1")
    with gallery(seed=17, size=1) as (root, engine), patch("app.main.maintain_avatars"):
        asyncio.run(asyncio.wait_for(exercise(root, engine, rollback), timeout=45))
