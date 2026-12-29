import asyncio
import json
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
from pydantic import SecretStr
from sqlalchemy import Table, select
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException

from app.main import create_app
from app.models import ArchiveItem, Avatar, MemeTag, Tag, User, UserLike, UserSession, Visitor, VisitorLike
from app.services.accounts import hash_password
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
        app = create_app(self.root, engine=self.engine)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.transport = ASGITransport(app=app)
        self.a = await self.client()
        self.b = await self.client()

    async def client(self):
        return await self.enterAsyncContext(AsyncClient(transport=self.transport,
                                            base_url="https://localhost/api/v1/"))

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

    async def test_profile_and_avatars(self):
        one = await signup(self.a,avatar_id=1)
        two = await signup(self.b,avatar_id=1)
        assert one["data"]["id"] == 1 and two["data"]["id"] == 2
        assert one["data"]["display_name"] == f"{USERNAME}#1"
        assert two["data"]["display_name"] == f"{USERNAME}#2"
        assert (await self.a.get("me")).json() == {"data":one["data"]}
        assert (await self.a.get("avatars")).json() == {"data":[{"id":1,"name":"可用"}]}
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
        for status, code in ((413, "INVALID_ARGUMENT"), (503, "INTERNAL_ERROR")):
            error = HTTPException(status, headers={"Retry-After": "12"})
            with patch("app.api.accounts.auth.current", side_effect=error):
                response = await self.a.get("me")
            assert response.status_code == status
            assert response.headers["retry-after"] == "12"
            assert response.json()["error"]["code"] == code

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
        old = token_urlsafe(18)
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
