"""Explicit fixture factory. Never reads or writes NAIWA_STORAGE."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI
from PIL import Image, ImageOps
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.orm import Session

from app.database import fixture_database, setting
from app.main import create_app
from app.services.labels import set_labels
from app.models import ArchiveItem, Avatar, Base, User
from app.schemas.accounts import Register
from app.services.accounts import hash_password
from app.schemas.archive import Count, Id
from app.services.images import placeholder
from app.services.ingest import Metadata


class SeedMeme(Metadata):
    id: Id
    likes: Count


def configured_account() -> Register | None:
    username = setting("NAIWA_MOCK_USERNAME")
    password = setting("NAIWA_MOCK_PASSWORD")
    if not username and not password:
        return None
    try:
        return Register.model_validate({"username": username, "password": password, "avatar_id": 1})
    except ValidationError:
        # Pydantic validation errors can include the raw credential.
        raise ValueError("请同时设置有效的 NAIWA_MOCK_USERNAME 和 NAIWA_MOCK_PASSWORD，或同时留空") from None


def create_mock_app() -> FastAPI:
    return create_fixture_app(configured_account())


def create_fixture_app(account: Register | None = None, *, redis_url: str = "") -> FastAPI:
    """Fresh temporary store. Tests choose explicitly whether to seed a user."""
    temp = TemporaryDirectory(prefix="naiwa-mock-")
    root = Path(temp.name)
    app = create_app(root, engine=fixture_database(root), redis_url=redis_url)
    app.state.temp_storage = temp
    app.state.session_cookie = "naiwa_mock_session"
    app.description = "本地 Mock。账号、图片和点赞均为临时测试数据，重启后还原。"
    Base.metadata.create_all(app.state.engine)
    seed = Path(__file__).parent / "services" / "seed.json"
    with Session(app.state.engine) as db, db.begin():
        folder = root / "avatars"
        folder.mkdir()
        for i, label in enumerate(["经典", "艺术"], 1):
            name = f"{i}.png"
            db.add(Avatar(id=i, name=label, filename=name, is_active=True))
            with Image.open(BytesIO(placeholder(i, "320")[0])) as image:
                ImageOps.fit(image, (256, 256)).save(folder / name, "PNG")
        if account is not None:
            db.flush()  # Official avatars must exist before the user references one.
            db.add(User(username=account.username, avatar_id=account.avatar_id,
                        password_hash=hash_password(account.password)))
        # Stable timestamps keep exported fixtures reproducible.
        epoch = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for meme in TypeAdapter(list[SeedMeme]).validate_json(seed.read_bytes()):
            original, _, ext = placeholder(meme.id, "original")
            with Image.open(BytesIO(original)) as image:
                width, height = image.size
            row = ArchiveItem(id=meme.id, name=meme.name, likes=meme.likes, legacy_likes=meme.likes,
                              created_at=epoch + timedelta(minutes=meme.id - 1), file_size=len(original),
                              extension=ext, width=width, height=height,
                              sha256=sha256(original).hexdigest())
            set_labels(db, row, meme.tag, meme.series)
            db.add(row)
            db.flush()
            for size in ("original", "320", "640"):
                path = root / row.media_key(size)
                if not path.exists():
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(placeholder(meme.id, size)[0])
    return app
