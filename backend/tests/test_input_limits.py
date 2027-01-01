"""Public API input and transaction tests using only isolated fixture databases."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from sqlalchemy import event, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.input_limits import MAX_BODY, MAX_QUERY
from app.database import begin_api_request
from app.main import create_app
from app.models import ArchiveItem, User, UserLike
from app.services.ingest import Metadata, ingest
from scripts.export_contract import DOCS
from tests.auth_helpers import signup
from tests.stores import store
from tests.test_live_api import client


class TestInputLimits(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.engine = self.enterContext(store(self.root))
        self.app = create_app(self.root, engine=self.engine)
        await self.enterAsyncContext(self.app.router.lifespan_context(self.app))
        self.api = await self.enterAsyncContext(client(self.app))

    async def test_body_limit_before_handler_and_streamed_body(self):
        headers = {"Content-Type": "application/json", "Origin": "http://localhost:5173"}

        async def parts(extra):
            yield b" " * (MAX_BODY - 2)
            yield b"{}" + extra

        for content in (b" " * (MAX_BODY + 1), parts(b" ")):
            response = await self.api.post("auth/register", headers=headers, content=content)
            assert response.status_code == 413
            assert response.json()["error"]["code"] == "INVALID_ARGUMENT"
            assert response.headers["cache-control"] == "private, no-store"
            assert response.headers["access-control-allow-origin"] == headers["Origin"]
        response = await self.api.post("auth/logout", headers=headers, content=parts(b""))
        assert response.status_code == 200
        with Session(self.engine) as db:
            assert not db.scalar(select(func.count()).select_from(User))

    async def test_submission_stream_is_bounded_independently_of_avatar_opt_in(self):
        headers = {"Content-Type": "application/octet-stream"}
        self.app.state.allow_custom_avatar = False
        raw = (DOCS / "mock/images/2.png").read_bytes()
        path = "me/submissions"
        assert (await self.api.post(path, headers=headers, content=raw)).status_code == 401
        await signup(self.api)
        assert (await self.api.put("me/avatar", headers=headers, content=raw)).status_code == 403
        assert (await self.api.post(path, json={})).status_code == 415

        async def stream(extra):
            for _ in range(5):
                yield bytes(1024 * 1024)
            yield extra

        for extra, expected in ((b"", 422), (b"x", 413)):
            result = await self.api.post(path, headers=headers, content=stream(extra))
            assert result.status_code == expected and result.json()["error"]["code"] == "INVALID_ARGUMENT"
        assert not (await self.api.get(path)).json()["data"]
        assert (await self.api.post(path, headers=headers, content=raw)).json()["status"] == "pending"

    async def test_community_writes_require_bounded_flat_json(self):
        for method, path in (("POST", "memes/1/comments"), ("PUT", "comments/1/vote"),
                             ("POST", "me/notifications/read")):
            assert (await self.api.request(method, path, content=b"{}")).status_code == 415
            headers = {"Content-Type": "application/json"}
            for body, expected in ((b" " * (MAX_BODY + 1), 413), (b'{"id":1,"id":2}', 422)):
                response = await self.api.request(method, path, content=body, headers=headers)
                assert response.status_code == expected and response.json()["error"]["code"] == "INVALID_ARGUMENT"

    async def test_json_validation_does_not_echo_unknown_keys(self):
        for body in ('{"private-field":1}', '{"username":"one","username":"two"}',
                     '{"username":[]}', '{"username":{}}', '{"user_id":true}',
                     '{"user_id":NaN}', '{"\\ud800":1}', '[' * 1200 + ']' * 1200):
            res = await self.api.post("auth/login", content=body, headers={"Content-Type": "application/json"})
            assert res.status_code == 422 and "private-field" not in res.text
        assert (await self.api.put("memes/1/like", json={"likes": 7})).status_code == 422
        assert not self.api.cookies

    async def test_query_limits_and_repeated_tags(self):
        for url in ("suggestions?q=%FF", "suggestions?q=%00", "memes?tag=%00", "memes?limit=2&limit=3",
                    "memes?sort=newest&sort=oldest", "memes?q=" + "x" * MAX_QUERY,
                    "memes?exclude_tag=a" + "&exclude_tag=b" * 10):
            assert (await self.api.get(url)).status_code == 422, url[:50]
        assert (await self.api.get("memes?tag=a&tag=b&exclude_tag=x&exclude_tag=y")).status_code == 200
        for field in ("name", "series", "tag"):
            with pytest.raises(ValidationError):
                Metadata.model_validate({field: ["a\0b"] if field == "tag" else "a\0b"})

    async def test_search_and_labels_are_bound_values(self):
        phrase = "O'Brien 100%_快乐"
        marker = "春天的图集"
        queries: list[str] = []

        def record(conn, cursor, statement, parameters, context, many):
            queries.append(statement)

        event.listen(self.engine, "before_cursor_execute", record)
        self.addCleanup(event.remove, self.engine, "before_cursor_execute", record)
        for file, label in (("1.jpg", phrase), ("2.png", "无关")):
            ingest((DOCS / "mock/images" / file).read_bytes(),
                   Metadata(name=label, tag=[label], series=marker), self.root, self.engine)
        for params in ({"q": phrase}, {"q": phrase, "mode": "text"}, {"tag": phrase, "series": marker}):
            page = await self.api.get("memes", params=params)
            assert page.status_code == 200 and page.json()["total"] == 1
        assert queries and all(phrase not in sql and marker not in sql for sql in queries)

    async def test_public_metadata_skips_session_but_likes_stay_personal(self):
        ingest((DOCS / "mock/images/1.jpg").read_bytes(),
               Metadata(tag=["春天"], series="合影"), self.root, self.engine)
        await signup(self.api)
        assert (await self.api.put("memes/1/like")).status_code == 200
        account_reads = []

        def record(conn, cursor, statement, parameters, context, many):
            if "sessions" in statement or "users" in statement:
                account_reads.append(statement)

        event.listen(self.engine, "before_cursor_execute", record)
        self.addCleanup(event.remove, self.engine, "before_cursor_execute", record)
        async with client(self.app) as guest:
            for path in ("tags", "series", "categories", "suggestions?q=春"):
                response = await self.api.get(path)
                assert response.status_code == 200
                assert response.json() == (await guest.get(path)).json()
                assert not account_reads, path
            assert (await self.api.get("me/likes")).json()["liked_ids"] == [1]
            assert account_reads
            assert (await guest.get("me/likes")).status_code == 401

    async def test_failed_vote_rolls_back_and_hides_database_details(self):
        ingest((DOCS / "mock/images/1.jpg").read_bytes(), Metadata(), self.root, self.engine)
        await signup(self.api)
        with patch("app.services.archive.LikeResult", side_effect=SQLAlchemyError("private-marker")):
            failed = await self.api.put("memes/1/like")
        assert failed.status_code == 500 and "private-marker" not in failed.text
        assert failed.json()["error"]["code"] == "INTERNAL_ERROR"
        with Session(self.engine) as db:
            assert db.get_one(ArchiveItem, 1).likes == 0 and db.get(UserLike, (1, 1)) is None
        assert (await self.api.put("memes/1/like")).json()["data"]["likes"] == 1

    async def test_unpublished_and_deleted_account_cannot_vote(self):
        from datetime import datetime, timezone

        ingest((DOCS / "mock/images/1.jpg").read_bytes(), Metadata(), self.root, self.engine)
        await signup(self.api)
        with Session(self.engine) as db, db.begin():
            db.get_one(ArchiveItem, 1).deleted_at = datetime.now(timezone.utc)
        assert (await self.api.put("memes/1/like")).status_code == 404
        with Session(self.engine) as db, db.begin():
            db.get_one(ArchiveItem, 1).deleted_at = None
            db.get_one(User, 1).deleted_at = datetime.now(timezone.utc)
        assert (await self.api.put("memes/1/like")).status_code == 401
        with Session(self.engine) as db:
            assert db.get_one(ArchiveItem, 1).likes == 0 and db.get(UserLike, (1, 1)) is None

    async def test_timeouts_are_scoped_to_api_transactions(self):
        if self.engine.dialect.name != "postgresql":
            self.skipTest("PostgreSQL transaction settings")
        with self.engine.connect() as conn:
            def settings():
                return conn.exec_driver_sql("""
                    SELECT current_setting('statement_timeout'), current_setting('lock_timeout'),
                           current_setting('transaction_read_only')
                """).one()

            before = settings()
            conn.rollback()
            commands = []
            event.listen(conn, "before_cursor_execute", lambda _, __, sql, *args: commands.append(sql))
            for write in (False, True):
                commands.clear()
                with Session(conn) as db, db.begin():
                    begin_api_request(db, write=write)
                    assert len(commands) == 1
                    assert tuple(settings()) == ("5s", "2s", "off" if write else "on")
                    if not write:
                        assert conn.exec_driver_sql("SHOW transaction_isolation").scalar_one() == "repeatable read"
                assert settings() == before
                conn.rollback()
