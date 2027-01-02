"""评论和回复。只有通过审核的内容可以作为回复、投票和公开头像的入口。"""
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Path, Query, Request, Response
from pydantic import Field, StringConstraints, field_validator
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.api.input_limits import PublicRoute, RATE_LIMIT
from app.models import ArchiveItem, Comment, CommentVote, Notification, User
from app.schemas.accounts import Success
from app.schemas.archive import Contract, Failure
from app.schemas.profiles import PublicPerson
from app.services import accounts as auth
from app.services.rate_limits import PUBLISH, VOTES, check_throttle
from app.services.archive import Archive
from app.services.ingest import lock_writes
from app.services.profiles import active_avatars, person

router = APIRouter(prefix="/api/v1", tags=["评论"], route_class=PublicRoute, responses={
    404: {"model": Failure, "description": "图片或评论不存在"},
    422: {"model": Failure, "description": "评论或参数无效"},
})
WRITE: dict[int | str, dict[str, Any]] = {
    401: {"model": Failure, "description": "请先登录"},
    403: {"model": Failure, "description": "请求来源不允许"},
}
Record = Annotated[int, Path(gt=0, le=2**63 - 1)]
Choice = Literal["up", "down"]


class Message(Contract):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    reply_to_id: int | None = Field(default=None, strict=True, gt=0, le=2**63 - 1)

    @field_validator("text")
    @classmethod
    def visible_text(cls, text: str):
        if any(ord(c) < 32 and c not in "\r\n\t" for c in text) or not any(c.isprintable() and not c.isspace() for c in text):
            raise ValueError("请填写评论正文")
        return text


class Reaction(Contract):
    choice: Choice | None


class ReactionResult(Reaction):
    likes: int


class CommentView(Contract):
    id: int
    root_id: int | None
    reply_to_id: int | None
    reply_to: str | None
    author: PublicPerson
    text: str
    created_at: datetime
    status: Literal["pending", "approved", "rejected"]
    reason: str | None = None
    likes: int
    vote: Choice | None


class Discussion(Contract):
    data: list[CommentView]
    total: int
    next_offset: int | None


def visible_to(viewer: int | None):
    approved = Comment.status == "approved"
    return or_(approved, Comment.user_id == viewer) if viewer else approved


def likes():
    return (select(func.count()).where(CommentVote.comment_id == Comment.id, CommentVote.choice == "up")
            .correlate(Comment).scalar_subquery())


def view(row, user, avatars, score=0, choice=None, target=None):
    at = row.created_at
    return CommentView(id=row.id, root_id=row.root_id, reply_to_id=row.reply_to_id,
                       reply_to=target, author=person(user, avatars), text=row.text,
                       created_at=at if at.tzinfo else at.replace(tzinfo=timezone.utc),
                       status=row.status, reason=row.reason if row.status == "rejected" else None, likes=score, vote=choice)


@router.get("/memes/{id}/comments", summary="按主评论分页，含回复及本人待审和退回内容")
def discussion(id: Record, request: Request, order: Literal["hot", "new"] = "hot",
               focus: int | None = Query(None, gt=0, le=2**63 - 1),
               offset: int = Query(0, ge=0, le=2**31 - 1)) -> Discussion:
    with auth.transaction(request, write=False) as db:
        user = auth.current(db, request, required=False)
        viewer = user.id if user else None
        Archive(db, request.app.state.root, viewer).get(id)
        visible = (Comment.meme_id == id, visible_to(viewer))
        total = db.scalar(select(func.count()).select_from(Comment).where(*visible))
        rank = [(Comment.user_id == viewer).desc()] if viewer else []
        if focus is not None:
            # 退回通知只允许发言人本人定位，其他人拿到链接也不能推断所在楼层。
            root = db.scalar(select(func.coalesce(Comment.root_id, Comment.id)).where(
                Comment.id == focus, *visible, Comment.status.in_(("approved", "rejected"))))
            if root is not None:
                rank.insert(0, (Comment.id == root).desc())
        if order == "hot":
            rank.append(likes().desc())
        roots = db.scalars(select(Comment.id).where(*visible, Comment.root_id.is_(None))
                           .order_by(*rank, Comment.id.desc()).offset(offset).limit(21)).all()
        page = roots[:20]
        choice = (select(CommentVote.choice).where(CommentVote.comment_id == Comment.id,
                  CommentVote.user_id == viewer).correlate(Comment).scalar_subquery())
        rows = db.execute(select(Comment, User, likes(), choice).join(User, User.id == Comment.user_id)
                          .where(*visible, User.deleted_at.is_(None),
                                 or_(Comment.id.in_(page), Comment.root_id.in_(page)))
                          .order_by(Comment.id)).all()
        avatars = active_avatars(db, [user for _, user, _, _ in rows])
        names = {row.id: author.username for row, author, _, _ in rows if row.root_id}
        groups: dict[int, list[CommentView]] = {key: [] for key in page}
        for row, author, score, vote in rows:
            groups[row.root_id or row.id].append(view(row, author, avatars, score, vote, names.get(row.reply_to_id)))
        return Discussion(data=[entry for group in groups.values() for entry in group], total=total,
                          next_offset=offset + 20 if len(roots) > 20 else None)


def missing():
    return auth.AccountError(404, "NOT_FOUND", "评论不存在或尚未公开")


@contextmanager
def writing(request: Request):
    with Session(request.app.state.engine) as db, db.begin():
        lock_writes(db, api=True)
        yield db, auth.current(db, request, write=True)


@router.post("/memes/{id}/comments", summary="提交评论或回复，等待审核", responses={
    **WRITE, **RATE_LIMIT,
})
def send(id: Record, message: Message, request: Request) -> CommentView:
    with auth.transaction(request, write=False) as db:
        owner = auth.current(db, request).id
    check_throttle(request, PUBLISH, target_id=owner)
    with writing(request) as (db, user):
        auth.require_feature(user, "comment")
        Archive(db, request.app.state.root, user.id).get(id)
        parent = None
        if message.reply_to_id is not None:
            parent = db.get(Comment, message.reply_to_id)
            if not parent or parent.meme_id != id or parent.status != "approved":
                raise missing()
        row = Comment(meme_id=id, user_id=user.id, text=message.text, status="pending",
                      root_id=(parent.root_id or parent.id) if parent else None, reply_to_id=message.reply_to_id)
        db.add(row)
        db.flush()
        target = db.get(User, parent.user_id).username if parent and parent.root_id else None
        return view(row, user, active_avatars(db, [user]), target=target)


@router.get("/comments/{id}/avatar", summary="可见评论作者的自定义头像", response_class=Response, responses={
    200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}},
})
def avatar(id: Record, request: Request):
    with auth.transaction(request, write=False) as db:
        viewer = auth.current(db, request, required=False)
        author = db.scalar(select(User).join(Comment, User.id == Comment.user_id)
                           .join(ArchiveItem, Comment.meme_id == ArchiveItem.id)
                           .where(Comment.id == id, visible_to(viewer.id if viewer else None),
                                  ArchiveItem.visible(), User.deleted_at.is_(None)))
        path = auth.user_avatar_path(request.app.state.root, author) if author else None
        if not path:
            raise missing()
        return Response(path.read_bytes(), media_type="image/png")


@router.put("/comments/{id}/vote", summary="赞、踩或取消评论投票", responses={**WRITE, **RATE_LIMIT})
def react(id: Record, body: Reaction, request: Request) -> ReactionResult:
    check_throttle(request, VOTES)
    with writing(request) as (db, user):
        author = db.scalar(select(Comment.user_id).join(ArchiveItem).where(
            Comment.id == id, Comment.status == "approved", ArchiveItem.visible()))
        if not author:
            raise missing()
        vote = db.get(CommentVote, (id, user.id))
        was_up = vote is not None and vote.choice == "up"
        if body.choice == "up" and not was_up:
            auth.require_feature(user, "like")
        if author != user.id and not was_up and body.choice == "up":
            db.add(Notification(user_id=author, liked_comment_id=id, liker_id=user.id))
        elif was_up and body.choice != "up":
            db.execute(delete(Notification).where(Notification.liked_comment_id == id, Notification.liker_id == user.id))
        if body.choice is None:
            if vote:
                db.delete(vote)
        elif vote:
            vote.choice = body.choice
        else:
            db.add(CommentVote(comment_id=id, user_id=user.id, choice=body.choice))
        db.flush()
        return ReactionResult(choice=body.choice, likes=db.scalar(select(likes()).select_from(Comment).where(Comment.id == id)))


@router.delete("/comments/{id}", summary="删除本人评论或回复，主评论连同回复一起删除", responses=WRITE)
def remove(id: Record, request: Request) -> Success:
    with writing(request) as (db, user):
        row = db.get(Comment, id)
        if not row or row.user_id != user.id:
            raise missing()
        db.delete(row)
        return Success()
