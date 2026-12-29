"""本机审核评论和回复。删除主评论时连同回复一起处理。"""
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, aliased

from admin.manage import Command, to_iso
from app.database import begin_request
from app.models import ArchiveItem, Comment, Notification, User
from app.services.ingest import lock_writes

Status = Literal["pending", "approved", "rejected"]


class Decision(Command):
    action: Literal["approve", "reject", "delete"]
    previous: Status
    replies: int = Field(ge=0, strict=True)
    reason: str | None = Field(default=None, max_length=120)


def reply_count():
    child = aliased(Comment)
    return select(func.count()).where(child.root_id == Comment.id).correlate(Comment).scalar_subquery()


def notify(db: Session, row: Comment):
    # 回复只通知直接对话的人。被回复的发言已删除时不能改发给楼主或投稿人。
    if row.root_id is not None:
        if row.reply_to_id is None:
            return
        recipient = db.scalar(select(Comment.user_id).where(
            Comment.id == row.reply_to_id, Comment.meme_id == row.meme_id, Comment.status == "approved"))
    else:
        recipient = db.scalar(select(ArchiveItem.contributor_id).where(ArchiveItem.id == row.meme_id))
    if recipient and recipient != row.user_id and db.scalar(
            select(User.id).where(User.id == recipient, User.deleted_at.is_(None))):
        db.add(Notification(user_id=recipient, comment_id=row.id))


def routes(engine: Engine):
    router = APIRouter(prefix="/comments")

    @router.get("")
    def listing(status: Status = "pending", picture: int | None = Query(None, gt=0, le=2**63 - 1),
                before: int | None = Query(None, gt=0, le=2**63 - 1)):
        with Session(engine) as db:
            begin_request(db, write=False)
            filters = [Comment.status == status]
            if picture:
                filters.append(Comment.meme_id == picture)
            count = db.scalar(select(func.count()).select_from(Comment).where(*filters))
            if before:
                filters.append(Comment.id < before)
            target = aliased(Comment)
            rows = db.execute(
                select(Comment, User.username, ArchiveItem.name, ArchiveItem.visible(), target.text, reply_count())
                .join(User, Comment.user_id == User.id).join(ArchiveItem, ArchiveItem.id == Comment.meme_id)
                .outerjoin(target, target.id == func.coalesce(Comment.reply_to_id, Comment.root_id))
                .where(*filters).order_by(Comment.id.desc()).limit(51)
            ).all()
            return {"count": count, "next_before": rows[49][0].id if len(rows) > 50 else None, "items": [
                {"id": row.id, "picture": row.meme_id, "name": name, "visible": visible,
                 "user_id": row.user_id, "username": nickname, "text": row.text, "created_at": to_iso(row.created_at),
                 "root_id": row.root_id, "context": context, "status": row.status, "replies": replies,
                 "reason": row.reason}
                for row, nickname, name, visible, context, replies in rows[:50]
            ]}

    @router.post("/{id}/review")
    def review(change: Decision, id: int = Path(gt=0, le=2**63 - 1)):
        reason = (change.reason or "").strip()
        if change.action == "reject":
            if not any(c.isprintable() and not c.isspace() for c in reason) or "\0" in reason:
                raise HTTPException(422, "请填写退回原因")
        elif change.reason is not None:
            raise HTTPException(422, "仅退回时可填写原因")
        with Session(engine) as db, db.begin():
            lock_writes(db)
            row = db.get(Comment, id, with_for_update=True)
            if row is None or row.status != change.previous:
                raise HTTPException(409, "评论已改变，请刷新后重试")
            if change.action == "delete":
                replies = db.scalar(select(func.count()).select_from(Comment).where(Comment.root_id == id))
                if replies != change.replies:
                    raise HTTPException(409, "回复数量已改变，请刷新后重新确认删除范围")
                db.delete(row)
                return {"count": replies + 1}
            if row.status != "pending":
                raise HTTPException(409, "这条评论已经审核过了")
            if change.action == "approve":
                if not db.scalar(select(ArchiveItem.id).where(ArchiveItem.id == row.meme_id, ArchiveItem.visible())):
                    raise HTTPException(409, "图片已下架或合并，暂时不能通过")
                if row.root_id and not db.scalar(select(Comment.id).where(
                        Comment.id == row.root_id, Comment.meme_id == row.meme_id, Comment.status == "approved")):
                    raise HTTPException(409, "原评论不可见，请刷新后重试")
                row.status = "approved"
                notify(db, row)
            else:
                row.status = "rejected"
                row.reason = reason
            row.reviewed_at = datetime.now(timezone.utc)
            db.add(Notification(user_id=row.user_id, review_comment_id=row.id, created_at=row.reviewed_at))
            return {"count": 1}

    return router
