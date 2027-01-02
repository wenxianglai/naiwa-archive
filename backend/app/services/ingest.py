"""Shared ingestion path for maintainers and, later, approved submissions."""
import hashlib
import math
import os
import warnings
from uuid import uuid4
from io import BytesIO
from pathlib import Path
from typing import Literal

from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database import begin_api_request, begin_request
from app.models import ArchiveItem, MemeMerge, RestoreSource
from app.services.explore_features import precompute
from app.services.labels import set_labels
from app.schemas.archive import Label, Size

PREVIEW_SIZES: tuple[Size, ...] = ("320", "640")


class Metadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Label | None = None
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
            source.load()
            ImageOps.exif_transpose(source, in_place=True)
            return ext, source


def preview(image: Image.Image, ext: str, limit: int) -> bytes:
    # Match Pillow thumbnail's aspect-ratio rounding without copying the full
    # image for each size. Both previews are sampled directly from the original.
    aspect = image.width / image.height
    if aspect <= 1:
        width = limit * aspect
        candidates = (math.floor(width), math.ceil(width))
        best = min(candidates, key=lambda w: abs(aspect - w / limit))
        size = (max(1, best), limit)
    else:
        height = limit / aspect
        candidates = (math.floor(height), math.ceil(height))
        best = min(candidates, key=lambda h: abs(aspect - limit / h) if h else 0)
        size = (limit, max(1, best))
    with image.resize(size, Image.Resampling.LANCZOS, reducing_gap=2.0) as thumb:
        thumb.info.clear()
        output = BytesIO()
        if ext == "jpg":
            thumb.save(output, "JPEG", quality=88)
        else:
            thumb.save(output, "PNG")
        return output.getvalue()


def prepare(raw: bytes, digest: str) -> tuple[ArchiveItem, dict[Size, bytes]]:
    ext, image = decode(raw)
    with image:
        item = ArchiveItem(file_size=len(raw), extension=ext, width=image.width,
                           height=image.height, sha256=digest)
        files: dict[Size, bytes] = {"original": raw}
        sizes = [size for size in PREVIEW_SIZES if max(image.size) > int(size)]
        if sizes:
            # Convert palette transparency once, before resampling.
            alpha = "A" in image.getbands() or "transparency" in image.info
            mode = "RGBA" if alpha and ext == "png" else "RGB"
            with image if image.mode == mode else image.convert(mode) as pixels:
                for size in sizes:
                    files[size] = preview(pixels, ext, int(size))
    return item, files


def lock_writes(db: Session, *, api: bool = False) -> None:
    if api:
        begin_api_request(db, write=True)
    else:
        begin_request(db, write=True)
    if db.get_bind().dialect.name == "postgresql":
        db.connection().exec_driver_sql("SELECT pg_advisory_xact_lock(3018751)")


def publish(root: Path, item: ArchiveItem, files: dict[Size, bytes],
            previous: tuple[str, bytes] | None = None) -> None:
    # Leave unknown files untouched, including orphans from a killed writer.
    if previous or any(os.path.lexists(root / item.media_key(size)) for size in files):
        item.media_version = uuid4().hex
    targets = {root / item.media_key(size): contents for size, contents in files.items()}
    if previous:
        extension, original = previous
        targets[root / "original" / f"{item.id}-{uuid4().hex}.{extension}"] = original
    created = []
    try:
        for path, contents in targets.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as output:
                created.append(path)
                output.write(contents)
                output.flush()
                os.fsync(output.fileno())
    except BaseException:
        # No COMMIT has been attempted yet. Only remove files we created.
        for path in reversed(created):
            path.unlink(missing_ok=True)
        raise
    # Never unlink after this point. If COMMIT is interrupted its outcome may
    # be unknown. A later retry can reuse the row or publish to a fresh path.


def reserved_media():
    """An active layer can still need its displayed file after a later replacement."""
    digest = MemeMerge.snapshot["after"]["media"]["sha256"].as_string()
    return select(digest.label("digest"), MemeMerge.target_id).where(MemeMerge.undone_at.is_(None))


def matches_image(*digests: str):
    sources = select(RestoreSource.meme_id).where(RestoreSource.sha256.in_(digests))
    reserved = reserved_media().subquery()
    owners = select(reserved.c.target_id).where(reserved.c.digest.in_(digests))
    return ArchiveItem.sha256.in_(digests) | ArchiveItem.id.in_(sources) | ArchiveItem.id.in_(owners)


def ingest(raw: bytes, metadata: Metadata, root: Path, engine: Engine, *, dry_run: bool = False,
           previous: bytes | None = None) -> Result:
    digest = hashlib.sha256(raw).hexdigest()
    source_digest = None
    history = None
    if previous is not None:
        extension, source = decode(previous)
        source.close()
        history = (extension, previous)
        source_digest = hashlib.sha256(previous).hexdigest()
    digests = (digest, source_digest) if source_digest else (digest,)
    duplicate = select(func.coalesce(ArchiveItem.merged_into_id, ArchiveItem.id)).where(matches_image(*digests))
    with Session(engine) as db:
        existing = db.scalar(duplicate)
    if existing is not None:
        return Result(status="duplicate", id=existing)
    item, files = prepare(raw, digest)
    if dry_run:
        return Result(status="ready")
    if engine.dialect.name == "postgresql":
        precompute(raw, digest, item.extension)
    with Session(engine, expire_on_commit=False) as db, db.begin():
        lock_writes(db)
        existing = db.scalar(duplicate)
        if existing is not None:
            return Result(status="duplicate", id=existing)
        register_item(db, item, metadata, source_digest)
        publish(root, item, files, history)
    return Result(status="imported", id=item.id)


def register_item(db: Session, item: ArchiveItem, metadata: Metadata, source_digest: str | None = None):
    """在持有写锁且已完成去重的事务里分配正式编号。"""
    item.name = metadata.name
    set_labels(db, item, metadata.tag, metadata.series)
    db.add(item)
    db.flush()
    if source_digest:
        db.add(RestoreSource(sha256=source_digest, meme_id=item.id))
        db.flush()
