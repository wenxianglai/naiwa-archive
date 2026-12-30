"""维护机上传已审核原图，Railway 定时任务按摘要生成预览。"""
import argparse
from base64 import b64encode
from hashlib import md5, sha256
from importlib import import_module
import os
from pathlib import Path
import re

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import database, storage_root
from app.models import ArchiveItem
from app.schemas.archive import Size
from app.services.archive import Archive
from app.services.ingest import prepare


def upload(client, bucket: str, root: Path | None, item: ArchiveItem) -> None:
    if root is not None:
        source = (root / item.media_key("original")).resolve()
        if not source.is_relative_to(root.resolve()):
            raise ValueError("原图路径越界")
        raw = source.read_bytes()
    else:
        obj = client.get_object(Bucket=bucket, Key=item.r2_key("original"))
        with obj["Body"] as stream:
            raw = stream.read()
    if sha256(raw).hexdigest() != item.sha256:
        raise ValueError(f"编号 {item.id} 的原图摘要不一致")
    if root is not None:
        files: dict[Size, bytes] = {"original": raw}
    else:
        media, files = prepare(raw, item.sha256)
        if (media.width, media.height, media.extension) != (item.width, item.height, item.extension):
            raise ValueError(f"编号 {item.id} 的图片属性不一致")
        del files["original"]
    for size, data in files.items():
        client.put_object(Bucket=bucket, Key=item.r2_key(size), Body=data,
                          ContentType="image/jpeg" if item.extension == "jpg" else "image/png",
                          ContentMD5=b64encode(md5(data, usedforsecurity=False).digest()).decode())


def publish(engine, client, bucket: str, root: Path | None, limit: int) -> int:
    with engine.connect() as conn:
        jobs = conn.execute(text("""
            SELECT meme_id, digest FROM naiwa_ops.publish WHERE staged = :staged ORDER BY queued_at, meme_id LIMIT :n
        """), {"n": limit, "staged": root is None}).all()
    failures = 0
    for item_id, digest in jobs:
        try:
            with Session(engine) as db:
                item = Archive(db, root or Path("."), None).media(item_id)
                if item.sha256 != digest:
                    continue
            upload(client, bucket, root, item)
            with engine.begin() as conn:
                done = ("DELETE FROM naiwa_ops.publish" if root is None
                        else "UPDATE naiwa_ops.publish SET staged=true, queued_at=now()")
                conn.execute(text(done + " WHERE meme_id=:id AND digest=:digest AND staged=:staged"),
                             {"id": item_id, "digest": digest, "staged": root is None})
        except Exception as exc:
            failures += 1
            with engine.begin() as conn:
                conn.execute(text("UPDATE naiwa_ops.publish SET queued_at=now() WHERE meme_id=:id AND digest=:digest"),
                             {"id": item_id, "digest": digest})
            print(f"编号 {item_id} 发布失败，保留任务：{type(exc).__name__}")
    print(f"读取 {len(jobs)} 个任务，失败 {failures} 个")
    return int(failures > 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stage", action="store_true", help="维护机上传原图")
    mode.add_argument("--worker", action="store_true", help="从私有桶读取原图并生成预览")
    args = parser.parse_args()
    if not 1 <= args.limit <= 10000:
        parser.error("一次处理 1 到 10000 条")
    engine = database()
    if not args.stage and not args.worker:
        with engine.connect() as conn:
            print("待发布", conn.scalar(text("SELECT count(*) FROM naiwa_ops.publish")))
        return 0
    account = os.environ["R2_ACCOUNT_ID"]
    if not re.fullmatch("[a-f0-9]{32}", account):
        parser.error("请检查 R2_ACCOUNT_ID")
    client = import_module("boto3").client(
        "s3", region_name="auto", endpoint_url=f"https://{account}.r2.cloudflarestorage.com",
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"], aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
    )
    return publish(engine, client, os.environ["R2_BUCKET"], storage_root() if args.stage else None, args.limit)


if __name__ == "__main__":
    raise SystemExit(main())
