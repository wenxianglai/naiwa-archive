"""示例图库：和 Mock API 一样的临时后端，但是里面是页面自己的 40 张奶蛙，看页面时用。

图片在 frontend/public/images/，名字、标签、系列、点赞数和收录的日期在旁边的 library.json。
接口还没有评论，所以 comments.json 和 faces/ 由页面自己读，见 src/data/samples.ts。
重启以后，注册的账号和点的赞都会还原。命令见 frontend/README.md。
"""
import json
import logging
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory

from fastapi import FastAPI
from PIL import Image, ImageOps
from pydantic import SecretStr
from sqlalchemy.orm import Session

HERE = Path(__file__).parent
IMAGES = HERE.parent / "public" / "images"
sys.path.insert(0, str(HERE.parents[1] / "backend"))  # 下面的 app 是后端的代码

from app.database import fixture_database
from app.main import create_app
from app.mock import configured_account
from app.models import Avatar, Base, User, UserLike
from app.services.accounts import hash_password
from app.services.ingest import prepare
from app.services.labels import set_labels


def picture_file(number: int) -> Path:
    return IMAGES / f"naiwa-{number:02d}.webp"


def as_jpeg(number: int) -> bytes:
    """图库只收 JPEG 和 PNG，页面的图片是 WebP。"""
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


def create_demo_app() -> FastAPI:
    library = json.loads((HERE / "library.json").read_text(encoding="utf-8"))
    temp = TemporaryDirectory(prefix="naiwa-demo-")
    root = Path(temp.name)
    app = create_app(root, engine=fixture_database(root))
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
        db.add(user)
        db.flush()
        now = datetime.now(timezone.utc)
        for age, number in enumerate(account["liked"]):  # 新的在前
            db.add(UserLike(user_id=user.id, meme_id=number, created_at=now - timedelta(minutes=age)))
    return app
