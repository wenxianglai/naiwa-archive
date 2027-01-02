import json
import os
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient
from jsonschema import Draft202012Validator
from PIL import Image
from sqlalchemy.orm import Session

from app.mock import configured_account, create_fixture_app, create_mock_app
from app.models import Comment
from tests.auth_helpers import signup, PASSWORD, NEW, USERNAME
from scripts.export_contract import DOCS, artifacts


class TestMockAccount(IsolatedAsyncioTestCase):
    async def test_secure_cookie_requires_https(self):
        with patch.dict(os.environ, NAIWA_SECURE_COOKIE="1"):
            app = create_fixture_app()
        async with app.router.lifespan_context(app), AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost/api/v1/"
        ) as api:
            await signup(api)
            assert (await api.get("me")).status_code == 401
            assert (await api.get("https://localhost/api/v1/me")).status_code == 200

    async def test_https_origins_require_https_and_secure_cookie(self):
        with patch.dict(os.environ, NAIWA_SECURE_COOKIE="0", NAIWA_ORIGINS="https://archive.example"):
            app = create_fixture_app()
        async with app.router.lifespan_context(app), AsyncClient(
            transport=ASGITransport(app=app), base_url="https://localhost/api/v1/",
            headers={"Origin": "https://archive.example"},
        ) as api:
            await signup(api)
            assert (await api.get("http://localhost/api/v1/me")).status_code == 403
            assert (await api.get("me")).status_code == 200
            assert all(cookie.secure for cookie in api.cookies.jar)
            response = await api.post("auth/logout")
            assert "secure" in response.headers["set-cookie"].lower()

    def test_optional_credentials_and_redacted_errors(self):
        with patch.dict(os.environ, NAIWA_MOCK_USERNAME="", NAIWA_MOCK_PASSWORD=""):
            assert configured_account() is None
        for username, password in [(USERNAME, ""), ("", PASSWORD), (USERNAME, PASSWORD * 129)]:
            with patch.dict(os.environ, NAIWA_MOCK_USERNAME=username, NAIWA_MOCK_PASSWORD=password):
                with self.assertRaises(ValueError) as error:
                    configured_account()
                assert PASSWORD not in str(error.exception)
                assert USERNAME not in str(error.exception)

    async def test_local_dotenv_login_and_private_export(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        (root / ".env").write_text(
            f"NAIWA_MOCK_USERNAME={USERNAME}\nNAIWA_MOCK_PASSWORD={PASSWORD}\n", encoding="utf-8"
        )
        self.enterContext(patch("app.database.PROJECT", root))
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("NAIWA_MOCK_USERNAME", None)
        os.environ.pop("NAIWA_MOCK_PASSWORD", None)
        with patch.dict(os.environ, NAIWA_MOCK_PASSWORD=NEW):
            account = configured_account()
            assert account is not None
            assert account.password.get_secret_value() == NEW
        app = create_mock_app()
        async with app.router.lifespan_context(app), AsyncClient(
            transport=ASGITransport(app=app), base_url="https://localhost/api/v1/"
        ) as api:
            assert (await api.get("me")).status_code == 401
            assert (await api.post("auth/login", json={"user_id": 1, "password": NEW})).status_code == 401
            login = await api.post("auth/login", json={"user_id": 1, "password": PASSWORD})
            assert login.status_code == 200 and login.json()["data"]["username"] == USERNAME
            assert "naiwa_mock_session" in api.cookies and "naiwa_session" not in api.cookies
            assert (await api.get("me")).json() == login.json()
            api.cookies.set("naiwa_session", "real-session-placeholder")
            assert (await api.post("auth/logout")).status_code == 200
            assert "naiwa_mock_session" not in api.cookies
            assert api.cookies["naiwa_session"] == "real-session-placeholder"
        files = await artifacts()
        for path, body in files.items():
            if path.endswith(".json"):
                assert USERNAME.encode() not in body and PASSWORD.encode() not in body
                assert json.loads(body) == json.loads((DOCS / path).read_bytes()), path


class TestContract(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        with patch.dict(os.environ, NAIWA_ORIGINS="http://localhost:5173", NAIWA_SECURE_COOKIE="0",
                        NAIWA_ALLOW_CUSTOM_AVATAR="1"):
            self.app = create_fixture_app()
        await self.enterAsyncContext(self.app.router.lifespan_context(self.app))
        self.transport = ASGITransport(app=self.app)
        self.base = "http://localhost/api/v1/"
        self.api = AsyncClient(transport=self.transport, base_url=self.base)
        self.addAsyncCleanup(self.api.aclose)

    async def test_mock_does_not_read_the_local_explore_index(self):
        result = await self.api.get("explore-neighbors")
        assert result.status_code == 200
        assert result.json() == {"pairs": {}, "matched": 0, "total": 0}

    async def test_openapi_and_fixtures(self):
        with patch.dict(os.environ, NAIWA_MOCK_USERNAME="", NAIWA_MOCK_PASSWORD="", NAIWA_SECURE_COOKIE="1",
                        NAIWA_ORIGINS="https://gallery.example", NAIWA_ALLOW_CUSTOM_AVATAR="1"):
            files = await artifacts()
        for filename, contents in files.items():
            if filename.endswith(".json"):
                self.assertEqual(json.loads(contents), json.loads((DOCS / filename).read_bytes()), filename)
            else:
                with Image.open(DOCS / filename) as saved, Image.open(BytesIO(contents)) as source:
                    self.assertEqual((saved.size, saved.format), (source.size, source.format))
        spec = self.app.openapi()
        username = spec["components"]["schemas"]["Register"]["properties"]["username"]
        Draft202012Validator.check_schema(username)
        validator = Draft202012Validator(username)
        assert validator.is_valid("二〇二六") and validator.is_valid("𠮷野")
        assert not validator.is_valid("小🐸")
        await signup(self.api)
        sample_png = (DOCS / "mock/images/2.png").read_bytes()
        submission = BytesIO()
        Image.new("RGB", (32, 32), "green").save(submission, "PNG")
        await self.api.put("me/avatar", content=sample_png, headers={"Content-Type": "application/octet-stream"})
        await self.api.patch("me", json={"profile_public": True})
        calls: list[tuple[str, str, dict[str, str | int] | bytes | None]] = [
            (path, method, None) for path, handlers in spec["paths"].items()
            if "/auth/" not in path and path != "/api/v1/me/avatar" and "/comments/" not in path and not path.endswith("/logout-all")
            for method in handlers if "requestBody" not in handlers[method]
        ]
        calls.extend([
            ("/api/v1/memes/{id}/comments","post",{"text": "契约评论"}),
            ("/api/v1/comments/{id}/avatar","get",None),
            ("/api/v1/comments/{id}/vote","put",{"choice": "up"}),
            ("/api/v1/comments/{id}","delete",None),
            ("/api/v1/me/notifications/read", "post", {"through": 1}),
            ("/api/v1/auth/register","post",{"username":"同名", "password":PASSWORD}),
            ("/api/v1/auth/logout","post",None),
            ("/api/v1/auth/login","post",{"user_id":2,"password":PASSWORD}),
            ("/api/v1/me","patch",{"username":"新的名字"}),
            ("/api/v1/me/avatar","put",sample_png),
            ("/api/v1/me/avatar","get",None),
            ("/api/v1/me/submissions","post",submission.getvalue()),
            ("/api/v1/me/recovery-code","post",{"current_password":PASSWORD}),
            ("/api/v1/me/password","put",{"current_password":PASSWORD,"new_password":NEW}),
            ("/api/v1/auth/reset-password","post",{"user_id":2,"new_password":PASSWORD}),
            ("/api/v1/auth/login","post",{"user_id":2,"password":PASSWORD}),
            ("/api/v1/me/logout-all","post",None),
            ("/api/v1/auth/login","post",{"user_id":2,"password":PASSWORD}),
            ("/api/v1/me","delete",{"current_password":PASSWORD}),
        ])
        assert {(p,m) for p,m,_ in calls} == {(p,m) for p,v in spec["paths"].items() for m in v}
        recovery_code = None
        for path, method, body in calls:
            meta = spec["paths"][path][method]
            with self.subTest(path=path, method=method):
                if path.endswith("/vote"):
                    with Session(self.app.state.engine) as db, db.begin():
                        db.get_one(Comment, 1).status = "approved"
                if path.endswith("reset-password"):
                    assert isinstance(body, dict) and recovery_code is not None
                    body["recovery_code"] = recovery_code
                if isinstance(body, bytes):
                    res = await self.api.request(
                        method, "http://localhost" + path.format(id=1),
                        content=body, headers={"Content-Type": "application/octet-stream"},
                    )
                else:
                    res = await self.api.request(
                        method, "http://localhost" + path.format(id=1), json=body,
                        params={"q": "艺"} if path.endswith("suggestions") else None,
                    )
                assert res.status_code == 200
                if path.endswith("recovery-code"):
                    recovery_code = res.json()["recovery_code"]
                formats = meta["responses"]["200"]["content"]
                mime = res.headers["content-type"]
                assert mime in formats
                if mime == "application/json":
                    schema = dict(formats[mime]["schema"], components=spec["components"])
                    Draft202012Validator(schema).validate(res.json())

    async def test_full_pagination(self):
        for sort in ("newest", "oldest", "likes"):
            params = {"limit": 5, "sort": sort}
            items = []
            for _ in range(5):
                page = (await self.api.get("memes", params=params)).json()
                assert page["total"] == 24
                items.extend(page["data"])
                params["cursor"] = page["next_cursor"]
            assert params["cursor"] is None
            assert {item["id"] for item in items} == set(range(1, 25))
            assert len(items) == 24
            if sort == "likes":
                assert items == sorted(items, key=lambda m: (-m["likes"], -m["id"]))
            else:
                assert items == sorted(items, key=lambda m: m["id"], reverse=sort == "newest")

    async def test_search(self):
        for path, expected in [
            ("?tag=艺术&tag=经典", [9, 4]), ("?tag=经典&series=画廊&sort=likes", [4, 9]),
            ("?q= 001 ", [1]), ("?q=黑板", [22, 17, 5, 1]), ("?q=不存在", []),
            ("/24/related", []), ("/1/related?limit=3", [17, 22, 5]),
        ]:
            rows = (await self.api.get("memes" + path)).json()["data"]
            assert [row["id"] for row in rows] == expected

    async def test_search_core_compatibility(self):
        # A real page-1 cursor from v1.2, issued before the new query parameters existed.
        token = "MGJkOGJkNDBjNTg2Y2U1MTo1"
        for suffix in ("", "&mode=legacy&sort=newest&tag_mode=all"):
            result = await self.api.get("memes?cursor=" + token + suffix)
            assert [item["id"] for item in result.json()["data"]] == [4, 3, 2, 1]
        spec = self.app.openapi()["paths"]["/api/v1/memes"]["get"]
        fields = {p["name"]: p for p in spec["parameters"]}
        assert fields["sort"]["schema"]["default"] == "newest"
        assert fields["mode"]["schema"]["default"] == "legacy"
        assert all(not p["required"] for p in fields.values())

    async def test_cursor_scope(self):
        await signup(self.api)
        first = (await self.api.get("memes?limit=1&tag=艺术&tag=经典")).json()
        token = first["next_cursor"]
        second = await self.api.get(f"memes?tag=经典&tag=艺术&cursor={token}")
        assert second.json()["data"][0]["id"] == 4
        for path in ["memes?sort=likes", "memes?tag=艺术", "memes/1/related?limit=2", "me/likes?limit=1"]:
            res = await self.api.get(f"{path}&cursor={token}")
            assert res.json()["error"]["code"] == "INVALID_CURSOR"

    async def test_accounts_and_idempotency(self):
        url = "memes/24/like"
        assert not self.api.cookies
        await signup(self.api)
        assert (await self.api.delete(url)).json()["data"]["likes"] == 0
        for _ in range(2):
            assert (await self.api.put(url)).json()["data"] == {"id": 24, "liked": True, "likes": 1}
        async with AsyncClient(transport=self.transport, base_url=self.base) as other:
            await signup(other)
            assert (await other.get("me/likes")).json()["total"] == 0
            assert (await other.get("memes/24")).json()["liked_ids"] == []
            assert (await other.delete(url)).json()["data"]["likes"] == 1
            assert (await other.put(url)).json()["data"]["likes"] == 2
            for path in ("me/likes", "memes", "memes/24"):
                assert (await self.api.get(path)).json()["liked_ids"] == [24]
            for _ in range(2):
                assert (await self.api.delete(url)).json()["data"]["likes"] == 1
            assert (await self.api.get("me/likes")).json()["total"] == 0
            assert (await other.get("memes/24")).json()["liked_ids"] == [24]

    async def test_media(self):
        for i, longest in [(1, 900), (2, 900), (3, 240), (4, 480)]:
            path = f"memes/{i}/image"
            original = await self.api.get(path)
            save = await self.api.get(path + "?download=true")
            assert original.content == save.content
            assert save.headers["content-disposition"].startswith("attachment")
            for size in (320, 640):
                response = await self.api.get(f"{path}?size={size}")
                with Image.open(BytesIO(response.content)) as picture:
                    assert max(picture.size) == min(size, longest)
                    assert picture.format is not None
                    assert Image.MIME[picture.format] == response.headers["content-type"]
                if longest <= size:
                    assert response.content == original.content

    async def test_errors(self):
        for path in ["memes/0", "memes/-2", "memes?limit=51", "memes?q=%20", "memes?tag=",
                     "memes?sort=bad", "memes/1/image?size=400", "memes?cursor=bad",
                     "memes?" + "&".join(["tag=经典"] * 11), "memes/500", "memes/500/image"]:
            response = await self.api.get(path)
            assert response.status_code in (404, 422), path
            assert set(response.json()["error"]) == {"code", "message"}
        assert (await self.api.post("memes/1/like")).status_code == 405
        assert (await self.api.post("submissions")).status_code == 404

    async def test_cors(self):
        for origin, status in [("http://localhost:5173", 200), ("https://example.org", 400)]:
            response = await self.api.options("memes/1/like", headers={
                "Origin": origin, "Access-Control-Request-Method": "PUT"})
            assert response.status_code == status
            if status == 200:
                assert response.headers["access-control-allow-origin"] == origin
                assert response.headers["access-control-allow-credentials"] == "true"
