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


def create_fixture_app(account: Register | None = None) -> FastAPI:
    """Fresh temporary store. Tests choose explicitly whether to seed a user."""
    temp = TemporaryDirectory(prefix="naiwa-mock-")
    root = Path(temp.name)
    app = create_app(root, engine=fixture_database(root))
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


def add_gif_fixture(app: FastAPI) -> None:
    """Opt-in example for a temporary Mock database. Leave the original 24 fixtures stable."""
    from app.services.ingest import ingest

    if not hasattr(app.state, "temp_storage") or app.state.engine.dialect.name != "sqlite":
        raise ValueError("GIF 示例仅用于临时 SQLite Mock")
    raw = BytesIO()
    with Image.new("RGBA", (200, 200)) as first, Image.new("RGBA", (200, 200)) as second:
        first.paste("#339969", (24, 60, 104, 140))
        second.paste("#cc6644", (96, 60, 176, 140))
        first.save(raw, "GIF", save_all=True, append_images=[second], duration=[120, 240], loop=0, disposal=2)
    result = ingest(raw.getvalue(), Metadata(name="透明动图示例", tag=["示例", "经典"], series="动图"),
                    app.state.root, app.state.engine)
    with Session(app.state.engine) as db, db.begin():
        db.get_one(ArchiveItem, result.id).created_at = datetime(2026, 1, 2, tzinfo=timezone.utc)


def create_gif_mock_app() -> FastAPI:
    app = create_fixture_app()
    add_gif_fixture(app)
    return app
