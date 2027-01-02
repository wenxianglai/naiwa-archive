import asyncio
from io import BytesIO
import json
import os
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from PIL import Image
from pydantic import SecretStr
from sqlalchemy import Table, event, select
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException

from app.main import create_app
from app.models import ArchiveItem, Avatar, MemeTag, Tag, User, UserLike, UserSession, Visitor, VisitorLike
from app.services.accounts import hash_password
from scripts.credit import credit
from scripts.export_contract import DOCS
from tests.auth_helpers import NEW, PASSWORD, USERNAME, signup
from tests.stores import store


class Accounts(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.engine = self.enterContext(store(self.root, revision="pg_0002"))
        raw = (DOCS / "mock/images/1.jpg").read_bytes()
        # Seed the old schema without selecting columns added by later migrations.
        (self.root / "original").mkdir()
        (self.root / "original/1.jpg").write_bytes(raw)
        with Session(self.engine) as db, db.begin():
            items = ArchiveItem.__table__
            assert isinstance(items, Table)
            db.execute(items.insert().values(
                sha256=sha256(raw).hexdigest(), extension="jpg", width=900, height=600,
                file_size=len(raw), likes=11))
            db.add(Tag(name="保留"))
            db.flush()
            db.add(MemeTag(meme_id=1, tag_id=1, position=0))
            digest = sha256(b"old").hexdigest()
            db.add(Visitor(visitor_hash=digest))
            db.flush()
            db.add(VisitorLike(visitor_hash=digest, meme_id=1))
            db.add(Avatar(name="可用", filename="1.png", is_active=True))
            db.add(Avatar(name="已停用", filename="2.png", is_active=False))
        (self.root / "avatars").mkdir()
        (self.root / "avatars/1.png").write_bytes((DOCS / "mock/images/2.png").read_bytes())
        if self.engine.dialect.name == "postgresql":
            with self.engine.connect() as conn:
                assert conn.exec_driver_sql("SELECT current_schema()").scalar().startswith("naiwa_test_")
                conn.rollback()
                config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
                config.attributes["connection"] = conn
                command.upgrade(config, "head")
        with patch.dict(os.environ, NAIWA_ALLOW_CUSTOM_AVATAR="1"):
            app = create_app(self.root, engine=self.engine)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.transport = ASGITransport(app=app)
        self.a = await self.client()
        self.b = await self.client()

    async def client(self):
        return await self.enterAsyncContext(AsyncClient(transport=self.transport,
                                            base_url="https://localhost/api/v1/"))

    async def test_me_without_session_skips_database(self):
        account = await signup(self.a)
        checkouts = []

        def record(*args):
            checkouts.append(True)

        event.listen(self.engine, "checkout", record)
        self.addCleanup(event.remove, self.engine, "checkout", record)
        for headers in ({}, {"cookie": "naiwa_session=invalid"}):
            response = await self.b.get("me", headers=headers)
            assert response.status_code == 401
            assert response.json()["error"]["code"] == "AUTH_REQUIRED"
        assert not checkouts
        assert (await self.a.get("me")).json()["data"] == account["data"]
        assert checkouts

    async def test_one_read_for_session_and_active_owner(self):
        account = await signup(self.a)
        assert (await self.a.put("memes/1/like")).status_code == 200
        reads = []

        def record(conn, cursor, statement, parameters, context, executemany):
            if statement.startswith("SELECT"):
                reads.append(statement)

        event.listen(self.engine, "after_cursor_execute", record)
        self.addCleanup(event.remove, self.engine, "after_cursor_execute", record)
        assert (await self.a.get("me")).json()["data"] == account["data"]
        assert len(reads) == 1
        assert (await self.a.get("memes/1")).json()["liked_ids"] == [1]

        # 留下未过期的会话，确认注销账号不会再显示个人点赞状态。
        with Session(self.engine) as db, db.begin():
            db.scalars(select(User)).one().deleted_at = datetime.now(timezone.utc)
        reads.clear()
        assert (await self.a.get("me")).status_code == 401
        assert len(reads) == 1
        assert (await self.a.get("memes/1")).json()["liked_ids"] == []

    async def test_upgrade_anonymous_and_guest_access(self):
        self.a.cookies.set("naiwa_visitor", "old")
        for method, path in [("GET","me"),("GET","me/likes"),("PUT","memes/1/like"),
                             ("DELETE","memes/1/like")]:
            r = await self.a.request(method, path)
            assert r.status_code == 401 and r.json()["error"]["code"] == "AUTH_REQUIRED"
        detail = (await self.a.get("memes/1")).json()
        created_at = detail["data"]["created_at"]
        assert created_at.endswith("Z")
        assert detail == {"data": {"id": 1, "likes": 11, "tag": ["保留"], "series": None,
                                   "name": None, "width": 900, "height": 600, "created_at": created_at},
                          "liked_ids": []}
        assert (await self.a.get("memes/1/image")).content == (DOCS / "mock/images/1.jpg").read_bytes()
        await signup(self.a)
        assert (await self.a.get("me/likes")).json()["total"] == 0
        assert (await self.a.delete("memes/1/like")).json()["data"]["likes"] == 11
        assert (await self.a.put("memes/1/like")).json()["data"]["likes"] == 12
        assert (await self.a.delete("memes/1/like")).json()["data"]["likes"] == 11

    async def test_public_profile_consent_attribution_and_removal(self):
        await signup(self.a, username="小蛙", login_name="private_login", avatar_id=1)
        await self.a.put("memes/1/like")
        with Session(self.engine) as db, db.begin():
            credit(db, 1, 1)
        for invalid in [{"likes_public": True}, {"bio": "字" * 81}, {"profile_public": "false"},
                        {"profile_public": None}, {"bio": "a\x00b"}]:
            assert (await self.a.patch("me", json=invalid)).status_code == 422
        assert (await self.b.patch("me", json={"profile_public": True})).status_code == 401
        assert (await self.b.get("users/1")).status_code == 404
        assert (await self.b.get("memes/1/people")).json() == {"contributor": None, "likers": []}
        await self.a.patch("me", json={"profile_public": True, "bio": " 喜欢蓝色 "})
        response = await self.b.get("users/1")
        assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
        page = response.json()
        assert page["profile"] == {"id": 1, "nickname": "小蛙", "bio": "喜欢蓝色", "avatar_id": 1,
                                   "has_custom_avatar": False, "posts": 1, "received": 12, "likes": None}
        assert [row["kind"] for row in page["data"]] == ["post"]
        assert (await self.b.get("users/1?tab=like")).status_code == 404
        people = (await self.b.get("memes/1/people")).json()
        assert people["contributor"]["nickname"] == "小蛙" and not people["likers"]
        await self.a.patch("me", json={"likes_public": True})
        page = (await self.b.get("users/1?limit=1")).json()
        assert page["profile"]["likes"] == 1 and page["liked_ids"] == []
        assert (await self.a.get("users/1")).json()["liked_ids"] == [1]
        cursor = page["next_cursor"]
        second = (await self.b.get("users/1", params={"cursor": cursor})).json()
        assert {page["data"][0]["kind"], second["data"][0]["kind"]} == {"like", "post"}
        assert second["next_cursor"] is None
        assert (await self.b.get("users/1", params={"cursor": cursor, "tab": "post"})).status_code == 422
        assert (await self.b.get("memes/1/people")).json()["likers"] == [people["contributor"]]
        raw = (DOCS / "mock/images/2.png").read_bytes()
        await self.a.put("me/avatar", content=raw, headers={"Content-Type": "application/octet-stream"})
        assert (await self.b.get("users/1/avatar")).headers["content-type"] == "image/png"
        await self.a.patch("me", json={"profile_public": False})
        assert (await self.b.get("users/1/avatar")).status_code == 404
        assert (await self.b.get("users/1", params={"cursor": cursor})).status_code == 404
        await self.a.patch("me", json={"profile_public": True})
        assert (await self.b.get("users/1")).json()["profile"]["likes"] is None
        assert (await self.b.get("users/1", params={"cursor": cursor})).status_code == 422
        with Session(self.engine) as db, db.begin():
            picture = db.get(ArchiveItem, 1)
            assert picture is not None
            picture.deleted_at = datetime.now(timezone.utc)
        page = (await self.b.get("users/1")).json()
        assert not page["data"] and not page["profile"]["received"]
        await self.a.request("DELETE", "me", json={"current_password": PASSWORD})
        assert (await self.b.get("users/1")).status_code == 404
        with Session(self.engine) as db:
            picture = db.get(ArchiveItem, 1)
            user = db.get(User, 1)
            assert picture is not None and picture.contributor_id is None
            assert user is not None and not user.bio

    async def test_concurrent_likes_keep_each_accounts_vote_and_original_count(self):
        # 迁移前的 11 个赞不属于这些测试账号。请求只进入本用例的临时图库。
        clients = [await self.client() for _ in range(8)]
        ids = [(await signup(client))["data"]["id"] for client in clients]
        path = "memes/1/like"

        async def check(likers):
            detail = (await self.a.get("memes/1")).json()
            assert detail["data"]["likes"] == 11 + len(likers)
            with Session(self.engine) as db:
                assert set(db.scalars(select(UserLike.user_id).where(UserLike.meme_id == 1))) == likers

        async def vote(likers):
            responses = await asyncio.gather(*(
                client.request("PUT" if uid in likers else "DELETE", path)
                for uid, client in zip(ids, clients, strict=True)
            ))
            for uid, response in zip(ids, responses, strict=True):
                assert response.status_code == 200
                assert response.json()["data"]["liked"] == (uid in likers)
            await check(likers)

        # 重复请求、全体取消、两组同时反向操作，最后带赞注销。
        for likers in (set(ids), set(ids), set(), set(), set(ids[::2]), set(ids[1::2]), set(ids)):
            await vote(likers)
        remaining = set(ids)
        for uid, client in zip(ids, clients, strict=True):
            response = await client.request("DELETE", "me", json={"current_password": PASSWORD})
            assert response.status_code == 200
            remaining.remove(uid)
            await check(remaining)

    async def test_profile_and_avatars(self):
        one = await signup(self.a,avatar_id=1)
        two = await signup(self.b,avatar_id=1)
        assert one["data"]["id"] == 1 and two["data"]["id"] == 2
        assert one["data"]["display_name"] == f"{USERNAME}#1"
        assert two["data"]["display_name"] == f"{USERNAME}#2"
        assert (await self.a.get("me")).json() == {"data":one["data"]}
        assert (await self.a.get("avatars")).json() == {
            "data": [{"id": 1, "name": "可用"}], "allow_custom_avatar": True,
        }
        assert (await self.a.get("avatars/1/image")).headers["content-type"] == "image/png"
        for avatar_id in (2, 999):
            missing = await self.a.get(f"avatars/{avatar_id}/image")
            assert missing.status_code == 404
            assert missing.json()["error"] == {"code": "NOT_FOUND", "message": "找不到头像"}
        for body in [{"role":"admin"},{"id":2},{"display_name":"冒名#2"},{"avatar_id":2},{"avatar_id":50},{"username":None},{}]:
            assert (await self.a.patch("me",json=body)).status_code == 422
        r = await self.a.patch("me",json={"avatar_id":None,"username":"新的_用户"})
        assert r.json()["data"] == {
            "id": 1, "username": "新的_用户", "display_name": "新的_用户#1", "avatar_id": None,
            "custom_avatar": None, "login_name": None,
            "profile_public": False, "likes_public": False, "bio": "",
        }
        assert (await self.b.get("me")).json()["data"] == two["data"]
        assert (await self.a.get("users/2")).status_code == 404
        with Session(self.engine) as db:
            user = db.get_one(User, 1)
            assert user.username == "新的_用户"
            assert user.password_hash.startswith("$argon2id$") and PASSWORD not in user.password_hash
            assert user.recovery_code_hash != one["recovery_code"]
            sessions = db.scalars(select(UserSession.token_hash)).all()
            assert len(sessions) == 2 and self.a.cookies["naiwa_session"] not in sessions

    async def test_http_exception_keeps_status_and_header(self):
        await signup(self.a)
        for status, code in ((413, "INVALID_ARGUMENT"), (503, "INTERNAL_ERROR")):
            error = HTTPException(status, headers={"Retry-After": "12"})
            with patch("app.api.accounts.auth.current", side_effect=error):
                response = await self.a.get("me")
            assert response.status_code == status
            assert response.headers["retry-after"] == "12"
            assert response.json()["error"]["code"] == code

    async def test_login_name_survives_renames_and_password_reset(self):
        created = await signup(self.a, username="小蛙", login_name="  Frog_小蛙9  ")
        assert created["data"]["login_name"] == "frog_小蛙9"
        edited = await self.a.patch("me", json={"username": "其他昵称"})
        assert edited.json()["data"]["login_name"] == "frog_小蛙9"
        assert (await self.a.post("auth/logout")).status_code == 200
        payload = {"login_name": "FROG_小蛙9", "password": PASSWORD}
        assert (await self.b.post("auth/login", json=payload)).json() == edited.json()
        reset = {"login_name": "Frog_小蛙9", "recovery_code": created["recovery_code"], "new_password": NEW}
        assert (await self.a.post("auth/reset-password", json=reset)).status_code == 200
        assert (await self.b.get("me")).status_code == 401
        bad = await self.b.post("auth/login", json=payload)
        unknown = await self.b.post("auth/login", json={**payload, "login_name": "其他昵称"})
        assert bad.status_code == unknown.status_code == 401 and bad.json() == unknown.json()
        by_number = await self.a.post("auth/login", json={"user_id": created["data"]["id"], "password": NEW})
        by_name = await self.b.post("auth/login", json={**payload, "password": NEW})
        assert by_name.status_code == 200 and by_name.json() == by_number.json() == edited.json()
        await self.a.request("DELETE", "me", json={"current_password": NEW})
        assert (await self.b.post("auth/login", json={**payload, "password": NEW})).status_code == 401

    async def test_login_name_unique_under_concurrent_registration(self):
        responses = await asyncio.gather(*[
            client.post("auth/register", json={"username": "昵称", "login_name": name, "password": PASSWORD})
            for client, name in [(self.a, "Frog_2"), (self.b, "frog_2")]
        ])
        created, conflict = sorted(responses, key=lambda response: response.status_code)
        assert created.status_code == 200 and conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "LOGIN_NAME_TAKEN"
        assert "set-cookie" not in conflict.headers and PASSWORD not in conflict.text
        with Session(self.engine) as db:
            assert len(db.scalars(select(User)).all()) == len(db.scalars(select(UserSession)).all()) == 1

    async def test_legacy_duplicate_nicknames_need_password_to_claim_login_name(self):
        one = await signup(self.a, username="同名")
        await signup(self.b, username="同名")
        credentials = {"login_name": "同名", "password": PASSWORD}
        assert (await self.a.post("auth/login", json=credentials)).status_code == 401
        claim = {"login_name": "同名", "current_password": PASSWORD}
        for fields in [{"login_name": "同名"}, {"current_password": PASSWORD}, {**claim, "username": "小蛙"}]:
            assert (await self.a.patch("me", json=fields)).status_code == 422
        assert (await self.a.patch("me", json={**claim, "current_password": NEW})).status_code == 401
        assert (await self.a.patch("me", json=claim)).status_code == 200
        assert (await self.b.patch("me", json=claim)).status_code == 409
        assert (await self.a.patch("me", json={**claim, "login_name": "改名"})).status_code == 422
        assert (await self.b.post("auth/login", json=credentials)).json()["data"]["id"] == one["data"]["id"]

    async def test_login_identifier_validation(self):
        for name in ["12", "_2_", "a", "A" * 21, "小 蛙", "名字#12", "🐸🐸", "Ｆｒｏｇ"]:
            invalid = {"username": "小蛙", "login_name": name, "password": PASSWORD}
            assert (await self.a.post("auth/register", json=invalid)).status_code == 422
        identities: list[dict[str, object]] = [
            {}, {"login_name": "小蛙", "user_id": 1}, {"login_name": None}, {"user_id": 0},
        ]
        for identity in identities:
            assert (await self.a.post("auth/login", json={**identity, "password": PASSWORD})).status_code == 422
            reset = {**identity, "recovery_code": NEW, "new_password": PASSWORD}
            assert (await self.a.post("auth/reset-password", json=reset)).status_code == 422

    async def test_username_characters_and_length(self):
        await signup(self.a, username="二〇二六")
        for name in ("𠮷野", "㐀㐀", "𠮷" * 20, "Ab_42", "蛙\U00033479"):
            response = await self.a.patch("me", json={"username": name})
            assert response.status_code == 200 and response.json()["data"]["username"] == name
        for name in ("𠮷", "𠮷" * 21, "小🐸", "张 三", "小蛙#2"):
            assert (await self.a.patch("me", json={"username": name})).status_code == 422

    async def test_malformed_credentials_and_body(self):
        headers = {"Content-Type": "application/json"}
        bad = await self.a.post("auth/login", content=b'{"password":"\xff"}', headers=headers)
        assert bad.status_code == 400 and bad.json()["error"]["code"] == "INVALID_ARGUMENT"
        await signup(self.a)
        broken = PASSWORD + "\ud83d"
        for path, payload in (
            ("auth/login", {"user_id": 1, "password": broken}),
            ("auth/register", {"username": USERNAME, "password": broken}),
            ("auth/reset-password", {"user_id": 1, "recovery_code": broken, "new_password": NEW}),
            ("auth/reset-password", {"user_id": 1, "recovery_code": NEW, "new_password": broken}),
            ("me/recovery-code", {"current_password": broken}),
        ):
            response = await self.a.post(path, content=json.dumps(payload).encode(), headers=headers)
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "INVALID_ARGUMENT"
            assert PASSWORD not in response.text

    async def test_password_boundaries(self):
        short, long = token_urlsafe(12)[:6], " " + "蛙🐸" * 63 + " "
        for invalid in (token_urlsafe(5)[:5], long + "a"):
            body = {"username": USERNAME, "password": invalid}
            assert (await self.a.post("auth/register", json=body)).status_code == 422
        signup_data = await signup(self.a, password=short)
        second = await signup(self.b, password=long)
        credentials = {"user_id": second["data"]["id"], "password": long}
        assert (await self.b.post("auth/login", json=credentials)).status_code == 200
        assert (await self.b.post("auth/login", json={**credentials, "password": long.strip()})).status_code == 401
        change = {"current_password": short}
        reset = {"user_id": signup_data["data"]["id"], "recovery_code": signup_data["recovery_code"]}
        for invalid in (token_urlsafe(5)[:5], long + "a"):
            assert (await self.a.put("me/password", json={**change, "new_password": invalid})).status_code == 422
            assert (await self.b.post("auth/reset-password", json={**reset, "new_password": invalid})).status_code == 422
        assert (await self.a.put("me/password", json={**change, "new_password": long})).status_code == 200
        result = await self.b.post("auth/reset-password", json={**reset, "new_password": short})
        assert result.status_code == 200 and result.json()["data"] == signup_data["data"]

    async def test_new_password_blocklist_preserves_login_sessions_and_recovery(self):
        common = "Password123"
        for value in (common, "123456", " " * 6, "5201314"):
            response = await self.a.post("auth/register", json={"username": USERNAME, "password": value})
            assert response.status_code == 422 and response.json()["error"]["code"] == "WEAK_PASSWORD"
            assert value not in response.text and "set-cookie" not in response.headers
        # An existing credential on the list can still prove ownership.
        with Session(self.engine) as db, db.begin():
            db.add(User(username=USERNAME, password_hash=hash_password(SecretStr(common))))
        login = await self.a.post("auth/login", json={"user_id": 1, "password": common})
        assert login.status_code == 200
        proof = {"current_password": common}
        code = (await self.a.post("me/recovery-code", json=proof)).json()["recovery_code"]
        reset = {"user_id": 1, "recovery_code": code, "new_password": common}
        for response in (
            await self.a.put("me/password", json={**proof, "new_password": common}),
            await self.b.post("auth/reset-password", json=reset),
        ):
            assert response.status_code == 422 and response.json()["error"]["code"] == "WEAK_PASSWORD"
            assert common not in response.text and code not in response.text
        assert (await self.a.get("me")).status_code == 200
        assert (await self.a.put("me/password", json={**proof, "new_password": NEW})).status_code == 200
        assert (await self.a.post("auth/login", json={"user_id": 1, "password": NEW})).status_code == 200
        # Match whole values only. A successful reset rotates the code and clears this cookie.
        reset["new_password"] = common + token_urlsafe(12)
        result = await self.a.post("auth/reset-password", json=reset)
        assert result.status_code == 200 and result.json()["recovery_code"] != code
        assert "naiwa_session" not in self.a.cookies
        assert (await self.b.post("auth/reset-password", json=reset)).status_code == 401

    async def test_session_cap_rotation_and_logout_all(self):
        first = await signup(self.a)
        await signup(self.b)
        credentials = {"user_id": first["data"]["id"], "password": PASSWORD}
        devices = [await self.client() for _ in range(5)]
        for device in devices:
            result = await device.post("auth/login", json=credentials)
            assert result.status_code == 200 and "Max-Age=2592000" in result.headers["set-cookie"]
        assert (await self.a.get("me")).status_code == 401
        assert (await self.a.post("me/logout-all")).status_code == 401
        old = devices[0].cookies["naiwa_session"]
        assert (await devices[0].post("auth/login", json=credentials)).status_code == 200
        assert devices[0].cookies["naiwa_session"] != old
        replay = await self.client()
        replay.cookies.set("naiwa_session", old)
        assert (await replay.get("me")).status_code == 401
        for device in devices:
            assert (await device.get("me")).status_code == 200
        forbidden = await devices[0].post("me/logout-all", headers={"Origin": "https://untrusted.test"})
        assert forbidden.status_code == 403
        assert (await devices[0].post("me/logout-all", json={"user_id": 2})).status_code == 422
        response = await devices[0].post("me/logout-all")
        assert response.json() == {"ok": True}
        assert "naiwa_session" not in devices[0].cookies
        cookie = response.headers["set-cookie"].lower()
        assert all(flag in cookie for flag in ("max-age=0", "secure", "httponly", "path=/api/v1", "samesite=lax"))
        for device in devices:
            assert (await device.get("me")).status_code == 401
        assert (await self.b.get("me")).status_code == 200
        reset = {"user_id": 1, "recovery_code": first["recovery_code"], "new_password": NEW}
        assert (await self.b.post("auth/reset-password", json=reset)).status_code == 200
        assert (await self.b.get("me")).json()["data"]["id"] == 2

    async def test_parallel_session_issuance_obeys_limit(self):
        await signup(self.a)
        devices = [await self.client() for _ in range(7)]
        login = {"user_id": 1, "password": PASSWORD}
        results = await asyncio.gather(*(c.post("auth/login", json=login) for c in devices))
        assert all(r.status_code == 200 for r in results)
        statuses = [(await c.get("me")).status_code for c in [self.a, *devices]]
        assert sorted(statuses) == [200] * 5 + [401] * 3
        with Session(self.engine) as db:
            assert len(db.scalars(select(UserSession)).all()) == 5

    async def test_legacy_password_can_log_in_and_change(self):
        old = token_urlsafe(96)
        with Session(self.engine) as db, db.begin():
            db.add(User(username="旧用户", password_hash=hash_password(SecretStr(old))))
        login = await self.a.post("auth/login", json={"user_id": 1, "password": old})
        assert login.status_code == 200 and login.json()["data"]["display_name"] == "旧用户#1"
        change = {"current_password": old, "new_password": PASSWORD}
        assert (await self.a.put("me/password", json=change)).status_code == 200
        assert (await self.a.post("auth/login", json={"user_id": 1, "password": PASSWORD})).status_code == 200

    async def test_session_logout_expiry_and_change_password(self):
        await signup(self.a)
        login = {"user_id":1,"password":PASSWORD}
        response = await self.b.post("auth/login",json=login)
        assert response.status_code == 200
        cookie = response.headers["set-cookie"].lower()
        assert all(word in cookie for word in ["httponly","secure","samesite=lax","path=/api/v1"])
        token = self.b.cookies["naiwa_session"]
        await self.b.post("auth/logout")
        self.b.cookies.set("naiwa_session",token)
        assert (await self.b.get("me")).status_code == 401
        assert (await self.a.get("me")).status_code == 200
        self.b.cookies.clear()
        await self.b.post("auth/login",json=login)
        change = {"current_password":PASSWORD,"new_password":NEW}
        assert (await self.a.put("me/password",json=change)).status_code == 200
        for c in (self.a,self.b):
            assert (await c.get("me")).status_code == 401
        assert (await self.b.post("auth/login",json=login)).status_code == 401
        assert (await self.b.post("auth/login",json={**login,"password":NEW})).status_code == 200
        with Session(self.engine) as db, db.begin():
            db.scalars(select(UserSession)).one().expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
        assert (await self.b.get("me")).status_code == 401

    async def test_one_time_recovery(self):
        signup_data = await signup(self.a)
        rotated = await self.a.post("me/recovery-code",json={"current_password":PASSWORD})
        assert rotated.json()["recovery_code"] != signup_data["recovery_code"]
        body = {"user_id":1, "recovery_code":signup_data["recovery_code"], "new_password":NEW}
        assert (await self.b.post("auth/reset-password",json=body)).status_code == 401
        body["recovery_code"] = rotated.json()["recovery_code"]
        results = await asyncio.gather(*[self.b.post("auth/reset-password",json=body) for _ in range(2)])
        assert sorted(r.status_code for r in results) == [200,401]
        assert next(r for r in results if r.status_code == 200).json()["recovery_code"] != body["recovery_code"]
        assert (await self.a.get("me")).status_code == 401
        assert (await self.b.get("me")).status_code == 401
        assert (await self.b.post("auth/login",json={"user_id":1,"password":NEW})).status_code == 200

    async def test_deletion_only_removes_own_votes(self):
        await signup(self.a)
        await signup(self.b)
        await asyncio.gather(self.a.put("memes/1/like"),self.b.put("memes/1/like"))
        path = "memes/1"
        assert (await self.b.get(path)).json()["data"]["likes"] == 13
        assert (await self.a.request("DELETE","me",json={"current_password":NEW})).status_code == 401
        assert (await self.a.request("DELETE","me",json={"current_password":PASSWORD})).status_code == 200
        assert (await self.a.get("me")).status_code == 401
        assert (await self.a.post("auth/login",json={"user_id":1,"password":PASSWORD})).status_code == 401
        assert (await self.b.get(path)).json()["data"]["likes"] == 12
        assert (await self.b.get("me/likes")).json()["liked_ids"] == [1]
        with Session(self.engine) as db:
            assert db.scalars(select(UserLike.user_id)).all() == [2]
            user = db.get_one(User, 1)
            assert user.deleted_at and not user.recovery_code_hash

    async def test_invalid_registration_rate_and_origin(self):
        for body in [{"username":"x","password":PASSWORD},{"username":"测试","password":token_urlsafe(3)},
                     {"role":"admin","username":"测试","password":PASSWORD}]:
            r = await self.a.post("auth/register",json=body)
            assert r.status_code == 422 and body["password"] not in r.text
        assert (await self.a.post("auth/logout",headers={"Origin":"https://untrusted.test"})).status_code == 403
        await signup(self.a)
        r = await self.a.put("memes/1/like",headers={"Origin":"https://untrusted.test"})
        assert r.status_code == 403
        responses = [await self.a.post("auth/login",json={"user_id":i,"password":NEW}) for i in range(1,12)]
        assert responses[0].json() == responses[1].json()
        assert responses[-1].status_code == 429 and 1 <= int(responses[-1].headers["retry-after"]) <= 60
        assert "no-store" in responses[-1].headers["cache-control"]

    async def upload_png(self):
        return await self.a.put("me/avatar", content=(DOCS / "mock/images/2.png").read_bytes(),
                                headers={"Content-Type": "application/octet-stream"})

    async def test_custom_avatar_requires_opt_in_and_preserves_previous_image(self):
        await signup(self.a)
        assert (await self.upload_png()).status_code == 200
        previous = (await self.a.get("me/avatar")).content
        with patch("app.database.PROJECT", self.root), patch.dict(os.environ):
            os.environ.pop("NAIWA_ALLOW_CUSTOM_AVATAR", None)
            app = create_app(self.root, engine=self.engine)
        async with app.router.lifespan_context(app), AsyncClient(
            transport=ASGITransport(app=app), base_url=self.a.base_url, cookies=self.a.cookies,
        ) as api:
            response = await api.put("me/avatar", content=(DOCS / "mock/images/1.jpg").read_bytes(),
                                     headers={"Content-Type": "application/octet-stream"})
            assert response.status_code == 403 and response.json()["error"]["code"] == "FORBIDDEN"
            assert (await api.get("avatars")).json() == {
                "data": [{"id": 1, "name": "可用"}], "allow_custom_avatar": False,
            }
            assert (await api.get("me/avatar")).content == previous
            assert (await api.patch("me", json={"avatar_id": 1})).status_code == 200
            assert (await api.get("me/avatar")).status_code == 404
            assert not list((self.root / "user_avatars").iterdir())

    async def test_custom_avatar_rejects_other_opt_in_values(self):
        with patch.dict(os.environ, NAIWA_ALLOW_CUSTOM_AVATAR="true"):
            app = create_app(self.root, engine=self.engine)
        async with app.router.lifespan_context(app), AsyncClient(
            transport=ASGITransport(app=app), base_url=self.a.base_url,
        ) as api:
            assert (await api.get("avatars")).json()["allow_custom_avatar"] is False

    async def test_locked_avatar_cleanup(self):
        from app.services import accounts

        await signup(self.a)
        aliased_avatar_dir = self.root / "avatars" / ".." / "user_avatars"
        assert (await self.upload_png()).status_code == 200
        unlink = Path.unlink

        def locked(path, *args, **kwargs):
            if path.suffix == ".png" and path.parent.samefile(aliased_avatar_dir):
                raise PermissionError("locked")
            return unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", locked):
            assert (await self.upload_png()).status_code == 200
            assert len(list(aliased_avatar_dir.glob("*.png"))) == 2
        accounts.retry_avatar_cleanup(self.root, self.engine)
        assert len(list(aliased_avatar_dir.glob("*.png"))) == 1
        assert (await self.a.get("me/avatar")).status_code == 200
        with patch.object(Path, "unlink", locked):
            assert (await self.a.patch("me", json={"avatar_id": 1})).status_code == 200
            assert (await self.upload_png()).status_code == 200
            result = await self.a.request("DELETE", "me", json={"current_password": PASSWORD})
            assert result.status_code == 200
            assert (await self.a.get("me")).status_code == 401
            accounts.retry_avatar_cleanup(self.root, self.engine)
            assert len(list(aliased_avatar_dir.glob("*.png"))) == 2
        accounts.retry_avatar_cleanup(self.root, self.engine)
        assert not list(aliased_avatar_dir.iterdir())

    async def test_avatar_failed_sync_preserves_previous_image(self):
        await signup(self.a)
        assert (await self.upload_png()).status_code == 200
        folder = self.root / "user_avatars"
        previous, = folder.iterdir()
        with patch("app.services.accounts.os.fsync", side_effect=OSError("sync failed")):
            with self.assertRaises(OSError):
                await self.upload_png()
        assert list(folder.glob("*.png")) == [previous]
        assert (await self.a.get("me/avatar")).content == previous.read_bytes()

    async def test_avatar_retry_after_rollback(self):
        from app.services import accounts

        await signup(self.a)
        assert (await self.upload_png()).status_code == 200
        folder = self.root / "user_avatars"
        previous, = folder.iterdir()
        with patch.object(accounts, "profile", side_effect=RuntimeError("rollback")):
            with self.assertRaises(RuntimeError):
                await self.upload_png()
        assert len(list(folder.glob("*.png"))) == 2
        from app.main import maintain_avatars

        stop = asyncio.Event()
        worker = asyncio.create_task(maintain_avatars(self.root, self.engine, stop))
        try:
            async with asyncio.timeout(5):
                while list(folder.glob("*pending")):
                    await asyncio.sleep(0.02)
        finally:
            stop.set()
            await worker
        assert list(folder.iterdir()) == [previous]
        assert (await self.a.get("me/avatar")).content == previous.read_bytes()

    async def test_avatar_content_type_and_limit(self):
        await signup(self.a)
        assert (await self.a.put("me/avatar", json={})).status_code == 415
        headers = {"Content-Type": "application/octet-stream"}
        for size, status in ((5 * 1024**2, 422), (5 * 1024**2 + 1, 413)):
            result = await self.a.put("me/avatar", content=bytes(size), headers=headers)
            assert result.status_code == status

    async def test_avatar_replaced_before_response_is_sent(self):
        from starlette.responses import Response

        await signup(self.a)
        assert (await self.upload_png()).status_code == 200
        expected = (await self.a.get("me/avatar")).content
        original = Response.__call__

        async def replace(response, scope, receive, send):
            if response.media_type == "image/png":
                assert (await self.a.patch("me", json={"avatar_id": 1})).status_code == 200
            await original(response, scope, receive, send)

        with patch.object(Response, "__call__", replace):
            result = await self.a.get("me/avatar")
        assert result.status_code == 200 and result.content == expected
        assert (await self.a.get("me/avatar")).status_code == 404

    async def test_custom_avatar_upload_and_cleanup(self):
        raw_jpg = (DOCS / "mock/images/1.jpg").read_bytes()
        raw_png = (DOCS / "mock/images/2.png").read_bytes()
        assert (await self.a.get("me/avatar")).status_code == 401
        assert (await self.a.put("me/avatar", content=raw_png,
                                 headers={"Content-Type": "application/octet-stream"})).status_code == 401

        await signup(self.a, avatar_id=1)
        assert (await self.a.get("me/avatar")).status_code == 404
        assert (await self.a.put("me/avatar", json={"bad": 1})).status_code == 415
        for bad in (b"", b"not-an-image"):
            r = await self.a.put("me/avatar", content=bad, headers={"Content-Type": "application/octet-stream"})
            assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_ARGUMENT"

        uploaded = await self.a.put("me/avatar", content=raw_jpg, headers={"Content-Type": "application/octet-stream"})
        assert uploaded.status_code == 200
        first_version = uploaded.json()["data"]["custom_avatar"]
        assert uploaded.json()["data"]["avatar_id"] is None and isinstance(first_version, str) and len(first_version) == 32
        img_res = await self.a.get("me/avatar")
        assert img_res.status_code == 200 and img_res.headers["content-type"] == "image/png"
        with Image.open(BytesIO(img_res.content)) as saved:
            assert saved.size == (256, 256) and saved.format == "PNG"
        assert list((self.root / "user_avatars").iterdir()) == [self.root / "user_avatars" / f"1-{first_version}.png"]

        replaced = await self.a.put("me/avatar", content=raw_png, headers={"Content-Type": "application/octet-stream"})
        assert replaced.status_code == 200
        second_version = replaced.json()["data"]["custom_avatar"]
        assert second_version and second_version != first_version
        assert list((self.root / "user_avatars").iterdir()) == [self.root / "user_avatars" / f"1-{second_version}.png"]

        switched = await self.a.patch("me", json={"avatar_id": 1})
        assert switched.status_code == 200
        assert switched.json()["data"]["avatar_id"] == 1 and switched.json()["data"]["custom_avatar"] is None
        assert (await self.a.get("me/avatar")).status_code == 404
        assert list((self.root / "user_avatars").iterdir()) == []

        again = await self.a.put("me/avatar", content=raw_png, headers={"Content-Type": "application/octet-stream"})
        assert again.status_code == 200 and again.json()["data"]["custom_avatar"]
        assert (await self.a.request("DELETE", "me", json={"current_password": PASSWORD})).status_code == 200
        assert list((self.root / "user_avatars").iterdir()) == []
