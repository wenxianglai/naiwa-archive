"""What 服务器 shows: tests of the website's API and of an import. None of them changes the library."""
import json
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from hashlib import sha256
from http.client import HTTPConnection, HTTPException as BrokenAnswer
from http.cookies import SimpleCookie
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.routing import APIRoute
from pydantic import BaseModel, JsonValue, ValidationError
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.accounts import router as account_routes
from app.api.comments import router as comment_routes
from app.api.notifications import router as notification_routes
from app.api.routes import router as archive_routes
from app.api.submissions import router as submission_routes
from app.database import begin_request, fixture_database
from app.models import ArchiveItem as Item, Base, SimilarMeme
from app.schemas.accounts import WithRecovery
from app.schemas.archive import Failure
from app.services.accounts import get_user, remove_account
from app.services.images import placeholder
from app.services.ingest import Metadata, decode, ingest, lock_writes, prepare, publish
from app.services.labels import set_labels

WEBSITE = "127.0.0.1:8000"
PATIENCE = 10  # seconds without an answer
CONTRACT = [*archive_routes.routes, *account_routes.routes, *submission_routes.routes, *comment_routes.routes,
            *notification_routes.routes]
STEPS = ("hash", "lookup", "decode", "previews", "lock", "labels", "files", "commit")


class Answer(BaseModel):
    code: int  # 0 when nothing came back
    ms: float
    body: JsonValue = None  # None when it isn't JSON, such as a picture


class NoAnswer(Exception):
    pass


def as_json(content: bytes) -> JsonValue:
    try:
        return json.loads(content)
    except ValueError:
        return None


def keeps_contract(method: str, path: str, kind: str, content: bytes) -> bool:
    """Whether a 200 brought what this address promises: a picture, or JSON with the right fields."""
    address = f"/api/v1{path}".partition("?")[0]
    for route in CONTRACT:
        if isinstance(route, APIRoute) and method in (route.methods or ()) and route.path_regex.match(address):
            if route.response_model is None:
                return kind.startswith("image/")
            try:
                # `display_name` is in the answers too, but the model computes it and takes no value for it.
                route.response_model.model_validate_json(content, extra="ignore")
            except ValidationError:
                return False
            return True
    return False


class Visitor:
    """Sends requests to the website's API as one browser does, with cookies of its own."""

    def __init__(self, website: str):
        self.website, self.cookies = website, SimpleCookie()

    def send(self, method: str, path: str, body: dict | bytes | None = None) -> Answer:
        if isinstance(body, bytes):
            headers = {"Content-Type": "application/octet-stream"}
            payload: str | bytes | None = body
        elif body:
            headers = {"Content-Type": "application/json"}
            payload = json.dumps(body)
        else:
            headers = {}
            payload = None
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{name}={cookie.value}" for name, cookie in self.cookies.items())
        connection = HTTPConnection(self.website, timeout=PATIENCE)
        start = perf_counter()
        try:
            connection.request(method, f"/api/v1{path}", payload, headers)
            response = connection.getresponse()
            content = response.read()
        except (OSError, BrokenAnswer):
            return Answer(code=0, ms=milliseconds(start, perf_counter()))
        finally:
            connection.close()
        ms = milliseconds(start, perf_counter())
        for cookie in response.headers.get_all("Set-Cookie", []):
            self.cookies.load(cookie)
        if response.status == 200 and not keeps_contract(method, path, response.headers.get_content_type(), content):
            return Answer(code=502, ms=ms, body={"error": {"message": "网站回答了 200，但是内容和约定的不一样"}})
        return Answer(code=response.status, ms=ms, body=as_json(content))


def is_running(website: str) -> bool:
    """Whether this is the website. Another program may use the port, but only the website answers an unknown
    address with an error of its own, and it does so even without its database."""
    try:
        return Failure.model_validate(Visitor(website).send("GET", "/").body).error.code == "NOT_FOUND"
    except ValidationError:
        return False


def milliseconds(start: float, end: float) -> float:
    return (end - start) * 1000


def visit(visitor: Visitor, picture: int, avatar: int | None) -> dict[str, Answer]:
    """Every call that needs an account, once, with a new account that is deleted at the end.
    A call that couldn't be tried has no answer, for example when nobody could log in before it."""
    answers = {}

    def call(name: str, method: str, path: str, body: dict | bytes | None = None) -> Answer:
        answers[name] = answer = visitor.send(method, path, body)
        if answer.code == 0:
            raise NoAnswer
        return answer

    try:
        old, new, last = (token_urlsafe(9) for _ in range(3))
        account = call("register", "POST", "/auth/register",
                       {"username": "后台的测试账号", "password": old, "avatar_id": avatar})
        if account.code != 200:
            return answers
        registered = WithRecovery.model_validate(account.body, extra="ignore")
        user, code, password = registered.data.id, registered.recovery_code, old

        call("like", "PUT", f"/memes/{picture}/like")
        call("likes", "GET", "/me/likes")
        call("unlike", "DELETE", f"/memes/{picture}/like")
        call("me", "GET", "/me")
        call("edit", "PATCH", "/me", {"username": "改过名字的测试账号"})
        avatars = visitor.send("GET", "/avatars")
        if avatars.code == 200 and isinstance(avatars.body, dict) and avatars.body.get("allow_custom_avatar") is True:
            call("upload_avatar", "PUT", "/me/avatar", placeholder(1, "320")[0])
            call("my_avatar", "GET", "/me/avatar")
        created = call("comment", "POST", f"/memes/{picture}/comments", {"text": "临时评论自检"})
        if created.code == 200 and isinstance(created.body, dict) and isinstance(created.body.get("id"), int):
            comment = created.body["id"]
            # 自检账号不审核自己的评论，待审投票应返回 404。
            call("comment_vote", "PUT", f"/comments/{comment}/vote", {"choice": "up"})
            call("comment_delete", "DELETE", f"/comments/{comment}")
        call("submissions", "GET", "/me/submissions")
        call("notifications", "GET", "/me/notifications")
        call("read_notifications", "POST", "/me/notifications/read", {"id": 1})
        # 用无效文件验证拒绝路径，服务器自检不产生待审图片。
        call("submit", "POST", "/me/submissions", b"not-an-image")
        recovery = call("recovery", "POST", "/me/recovery-code", {"current_password": password})
        if recovery.code == 200:
            code = WithRecovery.model_validate(recovery.body, extra="ignore").recovery_code
        # Both of these end every login.
        if call("password", "PUT", "/me/password", {"current_password": password, "new_password": new}).code == 200:
            password = new
        if call("reset", "POST", "/auth/reset-password",
                {"user_id": user, "recovery_code": code, "new_password": last}).code == 200:
            password = last

        login = {"user_id": user, "password": password}
        if call("login", "POST", "/auth/login", login).code != 200:
            return answers
        call("logoutAll", "POST", "/me/logout-all")
        if call("login", "POST", "/auth/login", login).code != 200:
            return answers
        call("logout", "POST", "/auth/logout")
        if call("login", "POST", "/auth/login", login).code != 200:
            return answers
        call("remove", "DELETE", "/me", {"current_password": password})
    except NoAnswer:
        pass
    return answers


@contextmanager
def empty_library() -> Iterator[tuple[Path, Engine]]:
    with TemporaryDirectory(prefix="naiwa-check-") as name:
        engine = fixture_database(Path(name))
        try:
            Base.metadata.create_all(engine)
            yield Path(name), engine
        finally:
            engine.dispose()  # Windows can't delete a file that is open


def can_write(folder: Path) -> bool:
    path = folder / f"check-{uuid4().hex}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path.write_bytes(placeholder(1, "original")[0])
        return True
    except OSError:
        return False
    finally:
        with suppress(OSError):
            path.unlink()


def read_original(root: Path, item: Item) -> bytes | None:
    """None when the file is gone, or isn't the one that was imported."""
    try:
        raw = (root / item.media_key("original")).read_bytes()
    except OSError:
        return None
    return raw if sha256(raw).hexdigest() == item.sha256 else None


def try_import() -> dict[str, bool]:
    """Imports made-up pictures and says whether each promise was kept."""
    picture, other = placeholder(1, "original")[0], placeholder(2, "original")[0]
    with empty_library() as (root, engine):
        first, second = (ingest(picture, Metadata(), root, engine) for _ in range(2))
        with Session(engine) as db:
            item = db.get_one(Item, first.id)
            previews = [root / item.media_key(size) for size in ("320", "640")]

        broken = root / "broken"
        broken.mkdir()
        (broken / "640").touch()  # a file in the place of a folder, so the last preview can't be written
        try:
            ingest(other, Metadata(), broken, engine)
        except OSError:
            with Session(engine) as db:
                is_undone = db.scalar(select(func.count()).select_from(Item)) == 1
            is_undone = is_undone and not any((broken / "original").iterdir())
        else:
            is_undone = False
        return {
            "duplicate": second.status == "duplicate" and second.id == first.id,
            "previews": all(path.is_file() for path in previews),
            "undone": is_undone,
        }


def time_import(raw: bytes, root: Path, engine: Engine) -> list[float]:
    """The milliseconds of each of the STEPS. `ingest` takes the same steps, and a test compares what both store."""
    ticks = [perf_counter()]

    def done():
        ticks.append(perf_counter())

    digest = sha256(raw).hexdigest()
    done()
    known = select(Item.id).where(Item.sha256 == digest)
    with Session(engine) as db:
        db.scalar(known)
    done()
    decode(raw)[1].close()
    done()
    item, files = prepare(raw, digest)  # this decodes the picture again
    done()
    with Session(engine) as db, db.begin():
        lock_writes(db)
        done()
        db.scalar(known)
        item.name = "测试"
        set_labels(db, item, ["测试"], "测试")
        db.add(item)
        db.flush()
        done()
        publish(root, item, files)
        done()
    done()
    steps = [milliseconds(start, end) for start, end in zip(ticks, ticks[1:])]
    previews = STEPS.index("previews")
    steps[previews] = max(0, steps[previews] - steps[STEPS.index("decode")])  # a small picture has no previews
    return steps


def routes(root: Path, engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/checks")

    def website(request: Request) -> tuple[str, bool]:
        """Where the website is, and whether its library is a temporary one that may be written to.

        The demo library runs the website and this admin in one process. The real admin has a process of its own,
        and never sends a write, because the website keeps the row of every account."""
        if not request.scope.get("root_path"):
            return WEBSITE, False
        host, port = request.scope["server"]
        return f"{host}:{port}", engine.dialect.name == "sqlite"

    @router.get("")
    def about(request: Request):
        address, writes = website(request)
        return {"website": address, "running": is_running(address), "writes": writes}

    @router.get("/call")
    def call(path: str, request: Request) -> Answer:
        return Visitor(website(request)[0]).send("GET", path)

    @router.get("/similar")
    def similar(picture: int):
        with Session(engine) as db:
            return db.scalars(select(SimilarMeme.similar_id).where(SimilarMeme.meme_id == picture)
                              .order_by(SimilarMeme.position)).all()

    def forget(user_id: int):
        """Deletes the test account if the website didn't, for example because it let nobody log in any more."""
        with Session(engine) as db, db.begin():
            begin_request(db, write=True)
            if user := get_user(db, user_id):
                remove_account(db, user)

    @router.post("/account")
    def account(picture: int, request: Request, avatar: int | None = None) -> dict[str, Answer]:
        address, writes = website(request)
        if not writes:
            raise HTTPException(403, "正式图库里不测会改数据的接口")
        answers = visit(Visitor(address), picture, avatar)
        if answers["register"].code == 200:
            forget(WithRecovery.model_validate(answers["register"].body, extra="ignore").data.id)
        if any(answer.code == 429 for answer in answers.values()):
            raise HTTPException(429, "一分钟里只能测几次账号，过一会儿再试")
        return answers

    @router.post("/import")
    def import_pictures():
        """Tests the import in a temporary library, and times it there with the newest pictures of this one."""
        with Session(engine) as db:
            newest = db.scalars(select(Item).where(Item.visible()).order_by(Item.id.desc()).limit(5))
            originals = {item.id: read_original(root, item) for item in newest}
        pictures = [raw for raw in originals.values() if raw] or [placeholder(1, "original")[0]]
        try:
            checks = {"disk": can_write(root / "original"), **try_import()}
            with empty_library() as library:
                times = [time_import(raw, *library) for raw in pictures]
        except (OSError, OperationalError) as exc:
            raise HTTPException(507, "硬盘写不进去") from exc
        return {
            "checks": checks,
            "damaged": [item_id for item_id, raw in originals.items() if raw is None],
            "steps": {step: sum(ms) / len(ms) for step, ms in zip(STEPS, zip(*times))},
        }

    return router
