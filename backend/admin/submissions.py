"""仅限本机的用户投稿审核。"""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

from fastapi import APIRouter, HTTPException, Path as PathParam, Response
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from admin import restore
from admin.manage import Command, to_iso
from app.database import begin_request
from app.models import ArchiveItem, Notification, Submission, User
from app.services.ingest import Metadata, lock_writes, matches_image, prepare, publish, register_item


class Review(Command):
    digest: str
    metadata: Metadata | None = None
    reason: str | None = Field(default=None, max_length=120)


def routes(root: Path, engine: Engine, *, cloud: bool = False):
    router = APIRouter(prefix="/submissions")
    pending = Submission.status == "pending"

    @router.get("")
    def queue():
        with Session(engine) as db:
            begin_request(db, write=False)
            count = db.scalar(select(func.count()).select_from(Submission).where(pending))
            rows = db.execute(select(Submission, User.username).join(User, User.id == Submission.user_id)
                              .where(pending, User.deleted_at.is_(None)).order_by(Submission.id).limit(100))
            return {"manual": cloud, "count": count, "items": [
                {"id": row.id, "user_id": row.user_id, "username": nickname, "digest": row.digest,
                 "width": row.width, "height": row.height, "created_at": to_iso(row.created_at)}
                for row, nickname in rows
            ]}

    @router.get("/{id}/image")
    def image(id: int = PathParam(gt=0, le=2**63 - 1), thumbnail: bool = False):
        with Session(engine) as db:
            field = Submission.thumbnail if thumbnail else Submission.payload
            raw = db.scalar(select(field).where(Submission.id == id, pending))
            if raw is None:
                raise HTTPException(404, "投稿已处理或不存在")
            return Response(raw, media_type="image/png" if raw.startswith(b"\x89PNG") else "image/jpeg")

    @router.post("/{id}/scan")
    def scan(digest: str, id: int = PathParam(gt=0, le=2**63 - 1)):
        if cloud:
            raise HTTPException(403, "云端未启用本机检测模型")
        with Session(engine) as db:
            raw = db.scalar(select(Submission.payload).where(Submission.id == id, pending, Submission.digest == digest))
        if not raw or sha256(raw).hexdigest() != digest:
            raise HTTPException(409, "投稿已改变，请刷新队列")
        result = restore.preview(root, raw, scan_only=True)
        return {"issues": result.issues}

    @router.post("/{id}/review")
    def review(change: Review, id: int = PathParam(gt=0, le=2**63 - 1)):
        reason = (change.reason or "").strip()
        if (change.metadata is None and not reason) or (change.metadata is not None and change.reason is not None) or "\0" in reason:
            raise HTTPException(422, "通过时请填写图片资料，退回时请填写原因")
        with Session(engine) as db, db.begin():
            lock_writes(db)
            row = db.scalar(select(Submission).where(Submission.id == id, pending).with_for_update())
            if row is None or row.digest != change.digest:
                raise HTTPException(409, "投稿已被处理或不存在，请刷新队列")
            if not db.scalar(select(User.id).where(User.id == row.user_id, User.deleted_at.is_(None)).with_for_update()):
                raise HTTPException(409, "投稿账号已注销")
            if change.metadata is not None:
                duplicate = db.scalar(select(ArchiveItem.id).where(matches_image(row.digest, row.source_digest)).limit(1))
                if duplicate:
                    raise HTTPException(409, f"图片已收录为 NW-{duplicate:06d}，请核对后退回，未更改原归属")
                raw = row.payload
                if not raw or sha256(raw).hexdigest() != row.digest:
                    raise HTTPException(409, "暂存图片校验失败，请退回重投")
                if not cloud:
                    restore.require_scan(root, row.digest)
                item, files = prepare(raw, row.digest)
                item.contributor_id = row.user_id
                register_item(db, item, change.metadata)
                row.meme_id = item.id
                row.status = "accepted"
            else:
                row.reason = reason
                row.status = "rejected"
            row.reviewed_at = datetime.now(timezone.utc)
            db.add(Notification(user_id=row.user_id, review_submission_id=row.id, created_at=row.reviewed_at))
            row.payload = row.thumbnail = None
            db.flush()
            if change.metadata is not None:
                publish(root, item, files)
            return {"status": row.status, "meme_id": row.meme_id}

    return router
