"""示例图库：和 Mock API 一样的临时后端，但是里面是页面自己的 40 张奶蛙，看页面时用。

图片在 frontend/public/images/，名字、标签、系列、点赞数和收录的日期在旁边的 library.json。
接口还没有评论，所以 comments.json 和 faces/ 由页面自己读，见 src/data/samples.ts。
重启以后，注册的账号和点的赞都会还原。命令见 frontend/README.md。
后台用的是同一个图库，所以在后台改的，刷新页面就看得到。
后台的动态页要有人，所以 activity.json 里有 12 个人近 12 周做的事。
"""
import json
import logging
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from secrets import token_urlsafe
from shutil import copy
from tempfile import TemporaryDirectory

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from PIL import Image, ImageOps
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

HERE = Path(__file__).parent
PROJECT = HERE.parents[1]
IMAGES = HERE.parent / "public" / "images"
WAITING = (523, 525, 645, 696, 790, 804, 807, 825)  # 后台的审核页用 inbox/ 里的这几张，525 和 645 馆里有很像的
ADMIN_PAGES = "http://127.0.0.1:5173/admin/"  # Vite 给的，改了 frontend/src/admin/ 马上就看得到
KINDS = ("like", "comment", "save", "submit")
sys.path.insert(0, str(PROJECT / "backend"))  # 下面的 admin 和 app 是后端的代码

from admin.dashboard import read_activity
from admin.manage import to_iso
from admin.server import create_app as create_admin
from app.database import fixture_database
from app.main import create_app
from app.mock import configured_account, create_gif_mock_app
from app.models import ArchiveItem, Avatar, Base, User, UserLike
from app.services.accounts import hash_password
from app.services.ingest import prepare
from app.services.labels import set_labels


def picture_file(number: int) -> Path:
    return IMAGES / f"naiwa-{number:02d}.webp"


def as_jpeg(number: int) -> bytes:
    """保留原有 Demo 的 WebP 转静态 JPEG 流程。"""
    output = BytesIO()
    with Image.open(picture_file(number)) as image:
        image.convert("RGB").save(output, "JPEG", quality=90)
    return output.getvalue()


def convert(number: int):
    raw = as_jpeg(number)
    return prepare(raw, sha256(raw).hexdigest())


def demo_login(username: str) -> tuple[str, SecretStr]:
    """仓库是公开的，所以示例账号的密码不写在 library.json 里。

    和 Mock API 一样，先用项目根目录的 .env 里的 NAIWA_MOCK_USERNAME 和 NAIWA_MOCK_PASSWORD。
    没有写的话，每次启动换一个密码，写在终端里。
    """
    if account := configured_account():
        return account.username, account.password
    password = token_urlsafe(6)
    logging.getLogger("uvicorn.error").info("示例账号：ID 1，这次的密码是 %s", password)
    return username, SecretStr(password)


def add_people(db: Session, root: Path, account: User) -> list[dict]:
    """加上 activity.json 里的人，和他们做的事。那里每天一行，今天在最后。
    一件事是 [第几个人, 那天的第几分钟, KINDS 里的第几种, 图片的编号]，第 0 个人是示例账号。
    点赞存进图库。评论、收藏和投稿，图库还没有地方存，所以返回它们。
    """
    activity = json.loads((HERE / "activity.json").read_text(encoding="utf-8"))
    official = len(list((root / "avatars").iterdir()))
    people = [account]
    for number, (name, face) in enumerate(activity["people"].items(), official + 1):
        with Image.open(HERE / "faces" / f"{face}.webp") as image:
            image.save(root / "avatars" / f"{number}.png")
        db.add(Avatar(id=number, name=name, filename=f"{number}.png", is_active=False))  # 停用的，注册时就选不到
        people.append(User(username=name, avatar_id=number, password_hash="!"))
    db.add_all(people)
    db.flush()

    now = datetime.now(timezone.utc)
    first: dict[User, datetime] = {}
    others = []
    for ago, actions in enumerate(reversed(activity["days"])):
        day = date.today() - timedelta(days=ago)
        for who, minute, kind, picture in actions:
            at = datetime.combine(day, time(minute // 60, minute % 60)).astimezone(timezone.utc)
            if at > now:
                continue
            person = people[who]
            person.last_login_at = max(at, person.last_login_at or at)
            first[person] = min(at, first.get(person, at))
            if KINDS[kind] == "like":
                db.add(UserLike(user_id=person.id, meme_id=picture, created_at=at))
            else:
                others.append({"user": person.id, "picture": picture, "kind": KINDS[kind], "at": to_iso(at)})
    for earlier, person in enumerate(reversed(people)):  # 编号小的先注册
        person.created_at = first[person] - timedelta(days=37 * earlier)
    return others


def connect_admin(app: FastAPI, root: Path, others: list[dict]) -> None:
    """后台和页面用同一个图库。退回时移动的是复制的图片，真正的 inbox/ 不会变。"""

    @app.get("/admin/", include_in_schema=False)
    def pages():
        return RedirectResponse(ADMIN_PAGES)

    @app.get("/admin/activity", include_in_schema=False)
    def activity():
        with Session(app.state.engine) as db:
            likes = read_activity(db)
            people = set(db.scalars(select(User.id).where(User.deleted_at.is_(None))))
            pictures = set(db.scalars(select(ArchiveItem.id).where(ArchiveItem.deleted_at.is_(None))))
        shown = [action for action in others if action["user"] in people and action["picture"] in pictures]
        return sorted([*likes, *shown], key=lambda action: action["at"])

    inbox = root / "inbox"
    inbox.mkdir()
    for name in (*(f"{number}.jpg" for number in WAITING), ".model.jsonl"):  # 图片，和模型怎么看它们
        file = PROJECT / "inbox" / name
        if file.exists():  # inbox/ 不在 Git 里，别人的电脑上可能没有
            copy(file, inbox)
    app.mount("/admin", create_admin(root, engine=app.state.engine, inbox=inbox, duplicate_review=False, demo=True))
    logging.getLogger("uvicorn.error").info("后台：%s", ADMIN_PAGES)


def create_demo_app() -> FastAPI:
    library = json.loads((HERE / "library.json").read_text(encoding="utf-8"))
    temp = TemporaryDirectory(prefix="naiwa-demo-")
    root = Path(temp.name)
    app = create_app(root, engine=fixture_database(root), demo=True)
    app.state.session_cookie = "naiwa_demo_session"
    app.state.temp_storage = temp
    app.description = "页面用的示例图库。账号、图片和点赞都是临时的，重启后还原。"
    Base.metadata.create_all(app.state.engine)

    pictures = library["pictures"]
    with ThreadPoolExecutor() as pool:
        converted = list(pool.map(convert, [picture["id"] for picture in pictures]))

    with Session(app.state.engine) as db, db.begin():
        (root / "avatars").mkdir()
        for number, avatar in enumerate(library["avatars"], 1):
            with Image.open(picture_file(avatar["picture"])) as image:
                ImageOps.fit(image.convert("RGB"), (256, 256)).save(root / "avatars" / f"{number}.png")
            db.add(Avatar(id=number, name=avatar["name"], filename=f"{number}.png", is_active=True))

        for picture, (row, files) in zip(pictures, converted):
            row.id, row.name, row.likes = picture["id"], picture["name"], picture["likes"]
            row.created_at = datetime.fromisoformat(library["addedOn"])
            set_labels(db, row, picture["tag"], picture["series"])
            db.add(row)
            db.flush()
            for size, contents in files.items():
                path = root / row.media_key(size)
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(contents)

        account = library["account"]
        username, password = demo_login(account["username"])
        user = User(username=username, avatar_id=account["avatar"], password_hash=hash_password(password))
        others = add_people(db, root, user)
    connect_admin(app, root, others)
    return app


def create_gif_demo_app() -> FastAPI:
    """Synthetic-only GIF demo. Never copy files from the developer's Inbox."""
    app = create_gif_mock_app()
    root = app.state.root
    inbox = root / "inbox"
    inbox.mkdir()
    app.mount("/admin", create_admin(root, engine=app.state.engine, inbox=inbox,
                                     duplicate_review=False, cloud=True, demo=True))
    return app
