"""Shared ingestion path for maintainers and, later, approved submissions."""
import hashlib
import warnings
from io import BytesIO
from pathlib import Path
from typing import Literal

from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database import begin_request
from app.models import ArchiveItem
from app.services.labels import set_labels
from app.schemas.archive import Label


class Metadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tag: list[Label] = []
    series: Label | None = None

    @field_validator("tag")
    @classmethod
    def unique_tags(cls, labels: list[str]) -> list[str]:
        return list(dict.fromkeys(labels))


class Result(BaseModel):
    status: Literal["imported", "duplicate", "ready", "error"]
    id: int | None = None
    message: str | None = None


def decode(raw: bytes) -> tuple[str, Image.Image]:
    # Validate the actual stream, including PNG checksums, then force pixel decoding.
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(BytesIO(raw), formats=("JPEG", "PNG")) as source:
            if getattr(source, "is_animated", False):
                raise ValueError("暂不支持动画")
            source.verify()
        with Image.open(BytesIO(raw), formats=("JPEG", "PNG")) as source:
            ext = "jpg" if source.format == "JPEG" else "png"
            image = ImageOps.exif_transpose(source)
            image.load()
            return ext, image


def preview(image: Image.Image, ext: str, limit: int) -> bytes:
    # Convert palette transparency before resizing to avoid jagged alpha edges.
    alpha = "A" in image.getbands() or "transparency" in image.info
    with image.convert("RGBA" if alpha and ext == "png" else "RGB") as thumb:
        thumb.thumbnail((limit, limit), Image.Resampling.LANCZOS)
        thumb.info.clear()
        output = BytesIO()
        if ext == "jpg":
            thumb.save(output, "JPEG", quality=88)
        else:
            thumb.save(output, "PNG")
        return output.getvalue()


def store_files(root: Path, engine: Engine, item: ArchiveItem, metadata: Metadata,
                files: dict[str, bytes]) -> Result:
    created = []
    with Session(engine, expire_on_commit=False) as session:
        try:
            # Serialize the duplicate check and ID allocation across CLI processes.
            begin_request(session, write=True)
            if engine.dialect.name == "postgresql":
                session.connection().exec_driver_sql("SELECT pg_advisory_xact_lock(3018751)")
            existing = session.scalar(select(ArchiveItem.id).where(ArchiveItem.sha256 == item.sha256))
            if existing is not None:
                return Result(status="duplicate", id=existing)
            set_labels(session, item, metadata.tag, metadata.series)
            session.add(item)
            session.flush()
            for size, contents in files.items():
                path = root / item.media_key(size)
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as output:
                    created.append(path)
                    output.write(contents)
            session.commit()
        except BaseException:
            # Never remove a pre-existing file, even if it collided with the new ID.
            for path in reversed(created):
                path.unlink(missing_ok=True)
            raise
    return Result(status="imported", id=item.id)


def ingest(raw: bytes, metadata: Metadata, root: Path, engine: Engine, *, dry_run: bool = False) -> Result:
    digest = hashlib.sha256(raw).hexdigest()
    with Session(engine) as session:
        existing = session.scalar(select(ArchiveItem.id).where(ArchiveItem.sha256 == digest))
    if existing is not None:
        return Result(status="duplicate", id=existing)

    ext, image = decode(raw)
    with image:
        item = ArchiveItem(file_size=len(raw), extension=ext, width=image.width,
                           height=image.height, sha256=digest)
        files = {"original": raw}
        for limit in (320, 640):
            if max(image.size) > limit:
                files[str(limit)] = preview(image, ext, limit)
    if dry_run:
        return Result(status="ready")
    return store_files(root, engine, item, metadata, files)
