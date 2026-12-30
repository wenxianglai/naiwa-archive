"""从私有媒体桶恢复管理端文件，所有原图逐张核对。"""

import os
import re
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from app.database import database, storage_root
from app.models import ArchiveItem
from app.services.ingest import prepare
from sqlalchemy import select
from sqlalchemy.orm import Session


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


def write(path, data):
    pending = path.with_suffix(".incoming")
    pending.write_bytes(data)
    os.replace(pending, path)


def hydrate():
    root = storage_root()
    for part in ["320", "640", "original", "inbox"]:
        (root / part).mkdir(exist_ok=True)
    db = database()
    with Session(db) as session:
        rows = session.scalars(select(ArchiveItem)).all()
        media = {}
        for item in rows:
            name = item.media_key("original")
            if not re.fullmatch(r"original/[0-9]+(?:-[a-f0-9]{32})?\.(jpg|png)", name) or not re.fullmatch(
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
        if origin.is_file():
            raw = origin.read_bytes()
        else:
            with s3.get_object(Bucket=bucket, Key=item.r2_key("original"))["Body"] as stream:
                raw = stream.read()
        if sha256(raw).hexdigest() != item.sha256:
            raise RuntimeError("digest mismatch")
        if not origin.exists():
            write(origin, raw)
        for size in ("320", "640"):
            path = root / item.media_key(size)
            if not path.is_file():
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
        with s3.get_object(Bucket=bucket, Key="private-transfer/inbox/" + seed)["Body"] as stream:
            raw = stream.read()
        if sha256(raw).hexdigest() != seed:
            raise ValueError("inbox")
        from base64 import b64decode

        name = b64decode(os.environ["INBOX_NAME"], validate=True).decode("utf8")
        if Path(name).name != name or Path(name).suffix.lower() not in (".jpg", ".png", ".jpeg"):
            raise ValueError("inbox path")
        write(root / "inbox" / name, raw)
        write(root / ".inbox-seeded", seed.encode())


if __name__ == "__main__":
    hydrate()
