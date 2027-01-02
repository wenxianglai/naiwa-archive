"""从私有媒体桶恢复管理端文件，所有原图逐张核对。"""

import os
import re
from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from admin.inbox import REASONS, REJECTED
from admin.merge_state import reserved_files
from admin.uploads import PICTURE_SUFFIXES
from app.database import database, storage_root
from app.models import ArchiveItem
from app.services.gif import decode_gif, is_gif, read_media
from app.services.ingest import prepare
from scripts.inbox_files import move_without_overwrite, review_lock
from sqlalchemy import select
from sqlalchemy.orm import Session, raiseload


def client():
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        region_name="auto",
        endpoint_url="https://" + os.environ["R2_ACCOUNT_ID"] + ".r2.cloudflarestorage.com",
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        config=Config(retries={"mode": "standard", "max_attempts": 6}, connect_timeout=10, read_timeout=45),
    )


def write(path, data, *, inbox_digest=None):
    # Concurrent hydrations must not share a staging file for different versions.
    stream = NamedTemporaryFile(dir=path.parent, prefix=".hydrate-", delete=False)
    pending = Path(stream.name)
    try:
        with stream:
            stream.write(data)
        if inbox_digest is not None:
            move_without_overwrite(pending, path, inbox_digest)
        else:
            os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def inbox_has(inbox, digest):
    # Match the review queue. Hidden, nested and misnamed waiting files cannot replace a usable seed.
    # A previous rejection is still a decision, even when made because of a bad suffix.
    mismatched_waiting = False
    for folder in [inbox, *(inbox / REJECTED / reason for reason in REASONS)]:
        if not folder.is_dir() or folder.resolve() != folder:
            continue
        for path in folder.iterdir():
            if (path.name.startswith(".") or path.suffix.lower() not in PICTURE_SUFFIXES
                    or path.is_symlink() or not path.is_file()):
                continue
            with path.open("rb") as stream:
                if file_digest(stream, "sha256").hexdigest() != digest:
                    continue
                if folder != inbox:
                    return not mismatched_waiting
                stream.seek(0)
                if is_gif(stream.read(6)) == (path.suffix.lower() == ".gif"):
                    return True
                mismatched_waiting = True
    return False


def hydrate():
    root = storage_root()
    for part in ["320", "640", "original", "inbox"]:
        directory = root / part
        directory.mkdir(exist_ok=True)
        if directory.resolve() != directory:
            raise RuntimeError("unsafe media folder")
    db = database()
    with Session(db) as session:
        rows = [*session.scalars(select(ArchiveItem).options(raiseload("*"))), *reserved_files(session)]
        media = {}
        for item in rows:
            name = item.media_key("original")
            if not re.fullmatch(r"original/[0-9]+(?:-[a-f0-9]{32})?\.(jpg|png|gif)", name) or not re.fullmatch(
                "[a-f0-9]{64}", item.sha256
            ):
                raise RuntimeError("unexpected media")
            if media.setdefault(name, item).sha256 != item.sha256:
                raise RuntimeError("conflicting media")
        if not media:
            raise RuntimeError("unexpected empty production gallery")
    db.dispose()
    s3 = client()
    bucket = os.environ["R2_BUCKET"]

    def one(item):
        origin = root / item.media_key("original")
        if origin.is_symlink():
            raise RuntimeError("unsafe original")
        source = origin.open("rb") if origin.is_file() else s3.get_object(
            Bucket=bucket, Key=item.r2_key("original")
        )["Body"]
        with source as stream:
            raw = read_media(stream, gif=item.extension == "gif")
        if sha256(raw).hexdigest() != item.sha256:
            raise RuntimeError("digest mismatch")
        covers = None
        if item.extension == "gif" or is_gif(raw):
            # Always derive both static covers from the verified bytes. This also
            # repairs missing or stale covers when the private bucket has only the original.
            media, covers = prepare(raw, item.sha256)
            if (media.extension, media.width, media.height, media.file_size, media.frame_count, media.duration_ms) != (
                item.extension, item.width, item.height, item.file_size, item.frame_count, item.duration_ms
            ):
                raise RuntimeError("inconsistent GIF metadata")
        if not origin.exists():
            write(origin, raw)
        for size in ("320", "640"):
            path = root / item.media_key(size)
            if path.is_symlink():
                raise RuntimeError("unsafe preview")
            if covers is not None:
                data = covers[size]
                if not path.is_file() or path.stat().st_size != len(data) or path.read_bytes() != data:
                    write(path, data)
            elif not path.is_file():
                try:
                    with s3.get_object(Bucket=bucket, Key=item.r2_key(size))["Body"] as stream:
                        data = stream.read()
                except s3.exceptions.NoSuchKey:
                    data = prepare(raw, item.sha256)[1][size]
                if not data:
                    raise RuntimeError("empty preview")
                write(path, data)

    with ThreadPoolExecutor(max_workers=7) as pool:
        for index, _ in enumerate(pool.map(one, media.values()), 1):
            if index % 250 == 0:
                print("media verified", index, flush=True)
    print("gallery ready", len(media), flush=True)
    seed = os.environ.get("INBOX_SEED")
    if seed and not (root / ".inbox-seeded").exists():
        if not re.fullmatch("[a-f0-9]{64}", seed):
            raise ValueError("seed")
        from base64 import b64decode

        name = b64decode(os.environ["INBOX_NAME"], validate=True).decode("utf8")
        suffix = Path(name).suffix.lower()
        if (Path(name).name != name or "\\" in name or name.startswith(".")
                or suffix not in PICTURE_SUFFIXES):
            raise ValueError("inbox path")
        inbox = root / "inbox"
        with review_lock(inbox):
            if inbox_has(inbox, seed):
                write(root / ".inbox-seeded", seed.encode())
                return
        with s3.get_object(Bucket=bucket, Key="private-transfer/inbox/" + seed)["Body"] as stream:
            raw = read_media(stream, gif=suffix == ".gif")
        if sha256(raw).hexdigest() != seed or (suffix == ".gif") != is_gif(raw):
            raise ValueError("inbox")
        if is_gif(raw):
            decode_gif(raw).image.close()
        with review_lock(inbox):
            if not inbox_has(inbox, seed):
                write(inbox / name, raw, inbox_digest=seed)
            write(root / ".inbox-seeded", seed.encode())


if __name__ == "__main__":
    hydrate()
