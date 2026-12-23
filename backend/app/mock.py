"""Explicit fixture factory. Never reads or writes NAIWA_STORAGE."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI
from PIL import Image
from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import ArchiveItem, Base
from app.schemas.archive import Meme
from app.services.images import placeholder


def create_mock_app() -> FastAPI:
    temp = TemporaryDirectory(prefix="naiwa-mock-")
    root = Path(temp.name)
    app = create_app(root)
    app.state.temp_storage = temp
    app.description = "Phase 0 · 本地 Mock。首次点赞设置匿名 Cookie，重启后还原。所有编号与图片均为测试数据。"
    Base.metadata.create_all(app.state.engine)
    seed = Path(__file__).parent / "services" / "seed.json"
    with Session(app.state.engine) as db, db.begin():
        for meme in TypeAdapter(list[Meme]).validate_json(seed.read_bytes()):
            original, _, ext = placeholder(meme.id, "original")
            with Image.open(BytesIO(original)) as image:
                width, height = image.size
            row = ArchiveItem(**meme.model_dump(), extension=ext, width=width, height=height,
                              sha256=sha256(original).hexdigest())
            db.add(row)
            for size in ("original", "320", "640"):
                path = root / row.media_key(size)
                if not path.exists():
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(placeholder(meme.id, size)[0])
    return app
