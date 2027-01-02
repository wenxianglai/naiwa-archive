"""What 服务器 in the admin tells about the website. No test reaches a website that is really running."""
import asyncio
from contextlib import asynccontextmanager
from io import BytesIO
import json
from pathlib import Path
import re
from socket import AF_INET, SOCK_STREAM, socket
from tempfile import TemporaryDirectory
from typing import TypedDict
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

import uvicorn
from fastapi import FastAPI, Response
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from admin import checks
from admin.checks import STEPS, Answer, empty_library, time_import, try_import, visit
from admin.server import create_app as create_admin
from app.main import create_app as create_public
from app.models import ArchiveItem as Item, SimilarMeme
from app.schemas.archive import Size
from app.services.images import placeholder
from app.services.ingest import Metadata, Result, ingest
from scripts.export_contract import DOCS
from tests.auth_helpers import PASSWORD
from tests.stores import store

ADMIN_HEADER = {"X-Naiwa-Admin": "1"}
CALLS = Path(__file__).resolve().parents[2] / "frontend/src/admin/features/server/calls.ts"


def _translucent_png(size=(400, 300)) -> bytes:
    buf = BytesIO()
    Image.new("RGBA", size, (10, 20, 30, 128)).save(buf, "PNG")
    return buf.getvalue()


@asynccontextmanager
async def live_server(app):
    """Serves `app` with uvicorn on a free loopback port of its own; yields its base URL."""
    sock = socket(AF_INET, SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        while not server.started:
            await asyncio.sleep(0.01)
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task


class TestCalls(TestCase):
    """The table of the page, in calls.ts"""

    def setUp(self):
        row = r"id: '(\w+)'.*method: '(\w+)', path: '([^']+)'(.*)}"
        self.calls = re.findall(row, CALLS.read_text(encoding="utf-8"))

    def test_the_page_tests_every_call_of_the_contract(self):
        paths = json.loads((DOCS / "openapi.json").read_bytes())["paths"]
        contract = [(method.upper(), re.sub(r"{\w+}", "{id}", path.removeprefix("/api/v1")))
                    for path, methods in paths.items() for method in methods]
        assert sorted((method, path) for _, method, path, _ in self.calls) == sorted(contract)

    def test_the_answers_of_the_account_round_carry_the_names_of_the_page(self):
        class Website(checks.Visitor):
            def send(self, method, path, body=None):
                if path == "/avatars":
                    return Answer(code=200, ms=1, body={"data": [], "allow_custom_avatar": True})
                return Answer(code=200, ms=1, body={
                    "data": {"id": 1, "username": "测试", "avatar_id": None},
                    "id": 7, "recovery_code": "", "sent": f"{method} {path}",
                })

        sent = {}
        for name, answer in visit(Website("test.invalid"), 7, None).items():
            assert isinstance(answer.body, dict)
            sent[name] = answer.body["sent"]
        assert sent == {name: f"{method} {path.replace('{id}', '7')}" for name, method, path, rest in self.calls
                        if method != "GET" or "needsLogin" in rest}


class TestImportCheck(IsolatedAsyncioTestCase):
    """POST /checks/import: what it promises, damaged originals and a disk that is full."""

    async def admin_client(self, root: Path, inbox: Path) -> tuple:
        engine = self.enterContext(store(root))
        app = create_admin(root, engine=engine, inbox=inbox)
        client = await self.enterAsyncContext(AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1"))
        return engine, client

    async def test_populated_library_is_reported_healthy_and_left_unchanged(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        root = tmp / "storage"
        engine, client = await self.admin_client(root, tmp / "inbox")
        ingest(placeholder(1, "original")[0], Metadata(tag=["保留"]), root, engine)
        ingest(placeholder(2, "original")[0], Metadata(), root, engine)
        with Session(engine) as db:
            before_rows = [(row.id, row.sha256) for row in db.scalars(select(Item))]
        before_files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())

        temporary = tmp / "temporary"
        temporary.mkdir()
        with patch("tempfile.tempdir", str(temporary)):
            response = await client.post("/checks/import", headers=ADMIN_HEADER)
        assert response.status_code == 200
        body = response.json()
        assert body["checks"] == {"disk": True, "duplicate": True, "previews": True, "undone": True}
        assert body["damaged"] == []
        assert set(body["steps"]) == set(STEPS)
        assert all(ms >= 0 for ms in body["steps"].values())

        with Session(engine) as db:
            after_rows = [(row.id, row.sha256) for row in db.scalars(select(Item))]
        after_files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
        assert after_rows == before_rows
        assert after_files == before_files
        assert not any(temporary.iterdir())

    async def test_empty_library_still_succeeds(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        _, client = await self.admin_client(tmp / "storage", tmp / "inbox")
        body = (await client.post("/checks/import", headers=ADMIN_HEADER)).json()
        assert body["checks"] == {"disk": True, "duplicate": True, "previews": True, "undone": True}

    async def test_disk_false_when_the_original_folder_is_blocked(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        root = tmp / "storage"
        root.mkdir()
        (root / "original").write_bytes(b"not a folder")
        _, client = await self.admin_client(root, tmp / "inbox")
        response = await client.post("/checks/import", headers=ADMIN_HEADER)
        assert response.status_code == 200
        assert response.json()["checks"] == {"disk": False, "duplicate": True, "previews": True, "undone": True}

    async def test_a_full_disk(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        _, client = await self.admin_client(tmp / "storage", tmp / "inbox")
        with patch.object(Path, "write_bytes", side_effect=OSError(28, "No space left on device")):
            response = await client.post("/checks/import", headers=ADMIN_HEADER)
        assert response.json()["checks"]["disk"] is False
        # The temporary library may be on another disk, and that one can be full too.
        with patch("tempfile.tempdir", str(tmp / "missing")):
            response = await client.post("/checks/import", headers=ADMIN_HEADER)
        assert (response.status_code, response.json()) == (507, {"detail": "硬盘写不进去"})

    async def test_damaged_originals_are_named_and_the_others_still_timed(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        root = tmp / "storage"
        engine, client = await self.admin_client(root, tmp / "inbox")
        ids = [ingest(placeholder(n, "original")[0], Metadata(), root, engine).id for n in range(1, 7)]
        with Session(engine) as db:
            files = [root / db.get_one(Item, item_id).media_key("original") for item_id in ids]
        files[0].unlink()  # not one of the newest five
        files[1].unlink()
        files[4].write_bytes(files[4].read_bytes()[:900])
        files[5].write_bytes(files[3].read_bytes())  # a fine picture, but not this one

        body = (await client.post("/checks/import", headers=ADMIN_HEADER)).json()
        assert body["damaged"] == [ids[5], ids[4], ids[1]]
        assert set(body["steps"]) == set(STEPS)

        for file in files[2:]:
            file.write_bytes(b"")
        body = (await client.post("/checks/import", headers=ADMIN_HEADER)).json()
        assert body["damaged"] == ids[:0:-1]
        assert set(body["steps"]) == set(STEPS)


class TestImportPromises(TestCase):
    """A test that always says yes is worth nothing, so here every promise is broken once."""

    def broken_promises(self, faulty) -> list[str]:
        with patch("admin.checks.ingest", faulty):
            return [name for name, is_kept in try_import().items() if not is_kept]

    def test_a_duplicate_is_imported(self):
        def faulty(*args):
            return Result(status="imported", id=ingest(*args).id)
        assert self.broken_promises(faulty) == ["duplicate"]

    def test_a_preview_is_missing(self):
        previews: tuple[Size, ...] = ("320", "640")
        for size in previews:
            def faulty(raw, metadata, root, engine):
                result = ingest(raw, metadata, root, engine)
                with Session(engine) as db:
                    (root / db.get_one(Item, result.id).media_key(size)).unlink(missing_ok=True)
                return result
            assert self.broken_promises(faulty) == ["previews"]

    def test_a_failed_import_leaves_something(self):
        def leaves_a_file(raw, metadata, root, engine):
            try:
                return ingest(raw, metadata, root, engine)
            except OSError:
                (root / "original" / "9.jpg").touch()
                raise

        def leaves_a_row(raw, metadata, root, engine):
            try:
                return ingest(raw, metadata, root, engine)
            except OSError:
                ingest(raw, metadata, root.parent, engine)
                raise

        def says_nothing(raw, metadata, root, engine):
            try:
                return ingest(raw, metadata, root, engine)
            except OSError:
                return Result(status="imported", id=2)

        for faulty in (leaves_a_file, leaves_a_row, says_nothing):
            assert self.broken_promises(faulty) == ["undone"]


class TestTimeImportMatchesIngest(TestCase):
    """`time_import` must store exactly what `ingest` stores, for the same bytes."""

    def assert_same_artifacts(self, raw: bytes) -> None:
        with empty_library() as (expected_root, expected_engine):
            expected = ingest(raw, Metadata(name="测试", tag=["测试"], series="测试"), expected_root, expected_engine)
            with Session(expected_engine) as db:
                row = db.get_one(Item, expected.id)
                fields = (row.sha256, row.file_size, row.width, row.height, row.extension, row.name, row.tag, row.series)
                sizes: tuple[Size, ...] = ("original", "320", "640")
                files = {name: (expected_root / row.media_key(name)).read_bytes()
                        for name in sizes if (expected_root / row.media_key(name)).is_file()}
        with empty_library() as (actual_root, actual_engine):
            time_import(raw, actual_root, actual_engine)
            with Session(actual_engine) as db:
                row = db.scalars(select(Item)).one()
                assert (row.sha256, row.file_size, row.width, row.height, row.extension, row.name, row.tag, row.series) == fields
                for name, content in files.items():
                    assert (actual_root / row.media_key(name)).read_bytes() == content

    def test_large_jpeg_with_both_previews(self):
        self.assert_same_artifacts(placeholder(1, "original")[0])  # 900x600, odd id -> jpeg

    def test_png_with_transparency(self):
        self.assert_same_artifacts(_translucent_png())

    def test_small_picture_without_previews(self):
        self.assert_same_artifacts(placeholder(3, "original")[0])  # 240x240, odd id -> jpeg

    def test_every_time_belongs_to_its_step(self):
        does = {"hash": "sha256", "decode": "decode", "previews": "prepare", "lock": "lock_writes",
                "labels": "set_labels", "files": "publish"}
        for step, name in does.items():
            # 只给被测步骤计时，避免磁盘写入或调度延迟干扰结果。
            with empty_library() as library, patch.object(checks, "perf_counter", return_value=0) as clock:
                def slow(*args, work=getattr(checks, name)):
                    clock.return_value += 1
                    return work(*args)

                with patch.object(checks, name, slow):
                    times = dict(zip(STEPS, time_import(placeholder(3, "original")[0], *library)))
            assert times == {key: 1000 if key == step else 0 for key in STEPS}


class TestMountedAccountRound(IsolatedAsyncioTestCase):
    """The account round, the call proxy and `running` against a real server with the admin mounted."""

    async def asyncSetUp(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        self.root = tmp / "storage"
        self.engine = self.enterContext(store(self.root))
        self.picture = ingest(placeholder(1, "original")[0], Metadata(), self.root, self.engine).id
        public_app = create_public(self.root, engine=self.engine)
        public_app.state.allow_custom_avatar = False
        public_app.mount("/admin", create_admin(self.root, engine=self.engine, inbox=tmp / "inbox"))
        base = await self.enterAsyncContext(live_server(public_app))
        self.client = await self.enterAsyncContext(AsyncClient(base_url=base, timeout=30))  # a busy computer needs more than 5 seconds

    async def test_writes_and_running_depend_on_the_engine_and_the_account_round_cleans_up(self):
        about = (await self.client.get("/admin/checks")).json()
        assert about["running"] is True  # the admin pinged the real, live website.
        response = await self.client.post("/admin/checks/account", params={"picture": self.picture},
                                          headers=ADMIN_HEADER)
        if self.engine.dialect.name != "sqlite":
            assert about["writes"] is False
            assert response.status_code == 403
            return
        assert about["writes"] is True
        assert response.status_code == 200
        answers = response.json()
        assert answers.pop("submit")["code"] == 422
        assert answers.pop("comment_vote")["code"] == 404
        assert answers.pop("comment")["body"]["status"] == "pending"
        assert answers.pop("comment_delete")["body"]["ok"]
        assert answers.pop("notifications")["body"]["unread"] == 0
        assert answers.pop("read_notifications")["body"]["ok"]
        assert answers["submissions"]["body"]["data"] == []
        assert set(answers) == {"register", "like", "likes", "unlike", "me", "edit", "submissions", "recovery",
                                "password", "reset", "login", "logout", "logoutAll", "remove"}
        assert all(answer["code"] == 200 for answer in answers.values())
        assert (await self.client.get("/admin/users")).json() == []
        with Session(self.engine) as db:
            assert db.get_one(Item, self.picture).likes == 0

    async def test_call_proxies_get_requests_to_the_mounted_website(self):
        listing = (await self.client.get("/admin/checks/call", params={"path": "/memes"})).json()
        assert listing["code"] == 200 and listing["body"]["total"] == 1

        suggestions = (await self.client.get("/admin/checks/call", params={"path": "/suggestions?q=hao"})).json()
        assert suggestions["code"] == 200 and isinstance(suggestions["body"]["data"], list)

        image = (await self.client.get("/admin/checks/call",
                                       params={"path": f"/memes/{self.picture}/image"})).json()
        assert image["code"] == 200 and image["body"] is None

        missing = (await self.client.get("/admin/checks/call", params={"path": "/memes/999999"})).json()
        assert missing["code"] == 404 and missing["body"]["error"]["code"] == "NOT_FOUND"

        private = (await self.client.get("/admin/checks/call", params={"path": "/me"})).json()
        assert private["code"] == 401

    async def test_large_original_does_not_hit_the_json_size_limit(self):
        raw = BytesIO()
        Image.new("RGB", (1024, 1024)).save(raw, "PNG", compress_level=0)
        picture = ingest(raw.getvalue(), Metadata(), self.root, self.engine).id
        path = f"/memes/{picture}/image?size=original"
        direct = await self.client.get("/api/v1" + path)
        assert direct.status_code == 200 and len(direct.content) > 2_000_000
        result = (await self.client.get("/admin/checks/call", params={"path": path})).json()
        assert result["code"] == 200 and result["body"] is None

    async def test_login_limit_before_logout_all(self):
        await self.check_login_limit_and_cleanup(prior_logins=10)

    async def test_login_limit_before_logout(self):
        await self.check_login_limit_and_cleanup(prior_logins=9)

    async def test_login_limit_before_removal(self):
        await self.check_login_limit_and_cleanup(prior_logins=8)

    async def check_login_limit_and_cleanup(self, prior_logins):
        if self.engine.dialect.name != "sqlite":
            self.skipTest("Only the demo library tests the accounts")
        for _ in range(prior_logins):
            await self.client.post("/api/v1/auth/login", json={"user_id": 1, "password": PASSWORD})
        response = await self.client.post("/admin/checks/account", params={"picture": self.picture},
                                          headers=ADMIN_HEADER)
        assert response.status_code == 429
        assert response.json() == {"detail": "一分钟里只能测几次账号，过一会儿再试"}
        assert (await self.client.get("/admin/users")).json() == []


class TestSimilarPictures(IsolatedAsyncioTestCase):
    async def test_the_best_one_comes_first(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        engine = self.enterContext(store(root))
        for number in (1, 2, 3):
            ingest(placeholder(number, "original")[0], Metadata(), root, engine)
        with Session(engine) as db, db.begin():
            db.add_all(SimilarMeme(meme_id=1, similar_id=other, position=n) for n, other in enumerate([3, 2]))
        admin = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=create_admin(root, engine=engine, inbox=root / "inbox")), base_url="http://127.0.0.1:8765"))
        assert (await admin.get("/checks/similar", params={"picture": 1})).json() == [3, 2]
        assert (await admin.get("/checks/similar", params={"picture": 2})).json() == []


class TestAdminAlone(IsolatedAsyncioTestCase):
    """The real admin has a process of its own, beside the website."""

    async def asyncSetUp(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        engine = self.enterContext(store(tmp / "storage"))
        app = create_admin(tmp / "storage", engine=engine, inbox=tmp / "inbox")
        self.client = await self.enterAsyncContext(AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1"))

    async def test_nobody_listens(self):
        with socket(AF_INET, SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            address = f"127.0.0.1:{sock.getsockname()[1]}"
        with patch("admin.checks.WEBSITE", address):
            about = (await self.client.get("/checks")).json()
            call = (await self.client.get("/checks/call", params={"path": "/memes"})).json()
        assert about == {"website": address, "running": False, "writes": False}
        assert call == {"code": 0, "ms": call["ms"], "body": None}

    @asynccontextmanager
    async def program(self):
        """Another program on the website's port. It answers every address with what is in the dict."""
        class Reply(TypedDict, total=False):
            status_code: int
            content: str
            media_type: str

        says: Reply = {}
        app = FastAPI()
        app.add_api_route("/{path:path}", lambda: Response(**says))
        async with live_server(app) as base:
            with patch("admin.checks.WEBSITE", base.removeprefix("http://")):
                yield says

    async def test_another_program_on_the_port_is_not_the_website(self):
        async with self.program() as says:
            for code, content in ((404, '{"detail": "Not Found"}'), (404, '{"error": "not found"}'), (404, "[1, 2]"),
                                  (404, '{"data": ['), (200, "<h1>hi</h1>"), (200, '{"data": ['), (500, "")):
                says.update(status_code=code, content=content, media_type="application/json")
                assert (await self.client.get("/checks")).json()["running"] is False, content

    async def test_a_200_that_breaks_the_contract_is_a_fault(self):
        page = {"data": [], "liked_ids": [], "total": 0, "next_cursor": None}
        me = {"data": {"id": 1, "username": "a", "avatar_id": None, "display_name": "a#1"}}
        cases = [
            (200, "/memes?limit=5", json.dumps(page), "application/json"),
            (200, "/me", json.dumps(me), "application/json"),
            (200, "/memes/1/image", "", "image/png"),
            (502, "/memes", "<h1>hi</h1>", "text/html"),
            (502, "/memes", '{"data": [', "application/json"),
            (502, "/memes", "{}", "application/json"),
            (502, "/memes?limit=5", json.dumps({**page, "total": None}), "application/json"),
            (502, "/memes/1", json.dumps(page), "application/json"),
            (502, "/memes/1/image?size=640", "{}", "application/json"),
        ]
        async with self.program() as says:
            for code, path, content, kind in cases:
                says.update(content=content, media_type=kind)
                call = (await self.client.get("/checks/call", params={"path": path})).json()
                assert call["code"] == code, (path, content)
                if code == 502:
                    assert call["body"] == {"error": {"message": "网站回答了 200，但是内容和约定的不一样"}}

    async def test_an_error_without_json_keeps_its_code(self):
        async with self.program() as says:
            for content in ("Internal Server Error", '{"error": '):
                says.update(status_code=500, content=content, media_type="application/json")
                call = (await self.client.get("/checks/call", params={"path": "/memes"})).json()
                assert (call["code"], call["body"]) == (500, None)

    async def test_a_website_that_never_answers(self):
        async def silent(scope, receive, send):
            assert scope["type"] == "http"  # uvicorn asks at the start too, and would wait for ever
            while (await receive())["type"] != "http.disconnect":
                pass
        async with live_server(silent) as base:
            with patch("admin.checks.WEBSITE", base.removeprefix("http://")), patch("admin.checks.PATIENCE", 0.3):
                call = (await self.client.get("/checks/call", params={"path": "/memes"})).json()
        assert (call["code"], call["body"]) == (0, None)
        assert 250 < call["ms"] < 3000

    async def test_the_account_round_is_refused(self):
        with patch("admin.checks.visit") as visit:
            response = await self.client.post("/checks/account", params={"picture": 1}, headers=ADMIN_HEADER)
        assert response.status_code == 403
        visit.assert_not_called()
