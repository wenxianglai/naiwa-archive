"""后台账号限制和逐条核对的近期动态管理。"""
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, StrictBool
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, load_only

from admin.manage import Command, to_iso
from app.database import begin_request
from app.models import ArchiveItem as Item, Comment, Submission, User, UserLike
from app.services.accounts import Feature, revoke_all, user_avatar_path
from app.services.archive import Archive
from app.services.ingest import lock_writes

Record = Annotated[int, Field(gt=0, le=2**63 - 1)]
Kind = Literal["like", "comment", "submit"]
LIMIT = 6


class Change(Command):
    feature: Feature
    disabled: StrictBool
    previous: list[Feature] = Field(max_length=7)


class ActivityKey(BaseModel):
    kind: Kind
    id: Record
    at: str
    status: str | None


class Remove(Command):
    rows: list[ActivityKey] = Field(min_length=1, max_length=LIMIT)


def account(db, user_id, *, lock=True):
    query = (select(User).options(load_only(User.id, User.restrictions, User.custom_avatar))
             .where(User.id == user_id, User.deleted_at.is_(None)))
    user = db.scalar(query.with_for_update() if lock else query)
    if user is None:
        raise HTTPException(404, "找不到这个用户")
    return user


def recent(db, user_id, kind):
    rows = []
    if kind in ("all", "like"):
        likes = (select(UserLike, Item.name).join(Item, Item.id == UserLike.meme_id)
                 .where(UserLike.user_id == user_id, Item.visible())
                 .order_by(UserLike.created_at.desc(), UserLike.meme_id.desc()).limit(LIMIT))
        for like, name in db.execute(likes):
            rows.append(dict(kind="like", id=like.meme_id, at=to_iso(like.created_at),
                             status=None, picture=like.meme_id, title=name))
    if kind in ("all", "comment"):
        comments = (select(Comment).join(Item, Item.id == Comment.meme_id)
                    .where(Comment.user_id == user_id, Item.visible())
                    .order_by(Comment.created_at.desc(), Comment.id.desc()).limit(LIMIT))
        for comment in db.scalars(comments):
            rows.append(dict(kind="comment", id=comment.id, at=to_iso(comment.created_at),
                             status=comment.status, picture=comment.meme_id, title=comment.text))
    if kind in ("all", "submit"):
        submissions = (select(Submission, Item.name, Item.id)
                       .outerjoin(Item, (Item.id == Submission.meme_id) & Item.visible())
                       .where(Submission.user_id == user_id, ~Submission.activity_hidden)
                       .order_by(Submission.created_at.desc(), Submission.id.desc()).limit(LIMIT))
        for submission, name, picture in db.execute(submissions):
            rows.append(dict(kind="submit", id=submission.id, at=to_iso(submission.created_at),
                             status=submission.status, picture=picture, title=name or f"投稿 #{submission.id}"))
    return sorted(rows, key=lambda row: row["at"], reverse=True)[:LIMIT]


def remove_activity(db, root, user_id, key):
    if key.kind == "like":
        row = db.get(UserLike, (user_id, key.id))
    else:
        row = db.get(Comment if key.kind == "comment" else Submission, key.id)
    if (not row or row.user_id != user_id or to_iso(row.created_at) != key.at
            or getattr(row, "status", None) != key.status or getattr(row, "activity_hidden", False)):
        raise HTTPException(409, "动态已改变，请刷新后重新确认")
    if key.kind == "submit":
        # 留下审核队列、历史记录和已收录的图片。
        row.activity_hidden = True
        return
    if not db.scalar(select(Item.id).where(Item.id == row.meme_id, Item.visible())):
        raise HTTPException(409, "图片已下架或合并，请刷新后重试")
    if key.kind == "like":
        Archive(db, root, user_id).set_like(key.id, False)
    else:
        if db.scalar(select(Comment.id).where(Comment.root_id == key.id).limit(1)):
            raise HTTPException(409, "评论下已有回复，请到评论页核对删除范围")
        db.delete(row)


def routes(root: Path, engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/users/{user_id}")

    @router.get("/avatar")
    def avatar(user_id: Record):
        with Session(engine) as db:
            path = user_avatar_path(root, account(db, user_id, lock=False))
            if path:
                try:
                    return Response(path.read_bytes(), media_type="image/png")
                except FileNotFoundError:
                    pass
            raise HTTPException(404, "找不到用户头像")

    @router.post("/restrictions")
    def restrict(user_id: Record, change: Change):
        with Session(engine) as db, db.begin():
            begin_request(db, write=True)
            user = account(db, user_id)
            disabled = set(user.restrictions)
            if set(change.previous) != disabled or ("ban" in disabled and change.feature != "ban"):
                raise HTTPException(409, "账号状态已改变，请刷新后重试")
            if change.disabled:
                disabled.add(change.feature)
            else:
                disabled.discard(change.feature)
            user.restrictions = sorted(disabled)
            if change.feature == "ban" and change.disabled:
                db.flush()
                revoke_all(db, user)
            return user.restrictions

    @router.get("/activity")
    def activity(user_id: Record, kind: Literal["all", "like", "comment", "submit"] = "all"):
        with Session(engine) as db:
            begin_request(db, write=False)
            account(db, user_id, lock=False)
            return recent(db, user_id, kind)

    @router.post("/activity/remove")
    def remove(user_id: Record, change: Remove):
        with Session(engine) as db, db.begin():
            lock_writes(db)
            account(db, user_id)
            if len({(key.kind, key.id) for key in change.rows}) != len(change.rows):
                raise HTTPException(422, "请勿重复选择动态")
            for key in change.rows:
                remove_activity(db, root, user_id, key)
            return {"count": len(change.rows)}

    return router
