"""只展示仍可见的原文和有效点赞。每次读取时重新核对点赞人的公开设置。"""
from datetime import datetime, timezone
from typing import Annotated, Literal, TypedDict

from fastapi import APIRouter, Query, Request
from pydantic import Field
from sqlalchemy import ColumnElement, false, func, or_, select, update

from app.api.input_limits import PublicRoute
from app.models import ArchiveItem, Comment, CommentVote, Notification, Submission, User, UserLike
from app.schemas.accounts import Success
from app.schemas.archive import Contract, Failure, Id
from app.schemas.profiles import PublicPerson
from app.services import accounts as auth
from app.services.profiles import active_avatars, person

router = APIRouter(prefix="/api/v1/me/notifications", tags=["消息"], route_class=PublicRoute, responses={
    401: {"model": Failure, "description": "请先登录"},
    422: {"model": Failure, "description": "参数无效"},
})


class MessageBase(Contract):
    id: Id
    name: str | None
    created_at: datetime
    read: bool


class MessageItem(MessageBase):
    meme_id: Id
    kind: Literal["reply", "submission"]
    comment_id: Id
    author: PublicPerson
    text: str


class LikeMessage(MessageBase):
    meme_id: Id
    kind: Literal["submission_like", "comment_like", "reply_like"]
    author: PublicPerson | None
    comment_id: Id | None
    text: str | None


class ReviewMessage(MessageBase):
    kind: Literal["submission_review", "comment_review", "reply_review"]
    outcome: Literal["approved", "rejected"]
    reason: str | None
    submission_id: Id | None
    comment_id: Id | None
    meme_id: Id | None
    text: str | None


class Inbox(Contract):
    user_id: Id
    unread: int
    data: list[MessageItem | LikeMessage | ReviewMessage]
    next_before: int | None


Number = Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]
Category = Literal["all", "likes", "comments", "reviews"]


class ReadOne(Contract):
    id: Number


class ReadThrough(Contract):
    through: Number
    category: Category | None = None
    include_likes: bool = False
    include_reviews: bool = False


def messages(owner: int, category: Category | None, include_likes: bool = False, include_reviews: bool = False):
    # 显式分类决定列表、未读数和批量已读的范围。未传分类时兼容旧客户端的开关。
    if category is not None:
        include_likes = category in ("all", "likes")
        include_reviews = category in ("all", "reviews")
    visible: ColumnElement[bool] = false()
    if category in (None, "all", "comments"):
        visible = (Notification.comment_id.is_not(None) & (Comment.status == "approved") & or_(
            (Comment.root_id.is_(None) & (ArchiveItem.contributor_id == owner)),
            (Comment.root_id.is_not(None) & Comment.reply_to_id.is_not(None))))
    if include_likes:
        liked_picture = select(UserLike.user_id).where(
            UserLike.user_id == Notification.liker_id, UserLike.meme_id == Notification.liked_meme_id).exists()
        liked_comment = select(CommentVote.user_id).where(
            CommentVote.user_id == Notification.liker_id, CommentVote.comment_id == Notification.liked_comment_id,
            CommentVote.choice == "up").exists()
        visible = or_(visible, (ArchiveItem.contributor_id == owner) & liked_picture,
                      (Comment.status == "approved") & (Comment.user_id == owner) & liked_comment)
    visible = visible & User.deleted_at.is_(None) & ArchiveItem.visible()
    if include_reviews:
        visible = or_(visible,
                      (Submission.user_id == owner) & Submission.status.in_(("accepted", "rejected")),
                      Notification.review_comment_id.is_not(None) & (Comment.user_id == owner)
                      & Comment.status.in_(("approved", "rejected")) & ArchiveItem.visible())
    # 退回的投稿没有公开图片，已下架或改归属的投稿也只链接到本人记录。
    return (select(Notification, Comment, User, ArchiveItem.name, Submission, ArchiveItem.id)
            .select_from(Notification)
            .outerjoin(Submission, Submission.id == Notification.review_submission_id)
            .outerjoin(Comment, Comment.id == func.coalesce(
                Notification.comment_id, Notification.liked_comment_id, Notification.review_comment_id))
            .outerjoin(User, User.id == func.coalesce(Notification.liker_id, Comment.user_id))
            .outerjoin(ArchiveItem, (ArchiveItem.id == func.coalesce(
                Notification.liked_meme_id, Comment.meme_id, Submission.meme_id))
                & or_(Notification.review_submission_id.is_(None),
                      ArchiveItem.visible() & (ArchiveItem.contributor_id == owner)))
            .where(Notification.user_id == owner, visible))


class MessageFields(TypedDict):
    id: int
    name: str | None
    created_at: datetime
    read: bool


def describe(item: Notification, comment: Comment | None, actor: User | None, name: str | None,
             submission: Submission | None, picture: int | None, avatars: set[int]):
    created = item.created_at
    common = MessageFields(id=item.id, name=name, read=item.read_at is not None,
                           created_at=created if created.tzinfo else created.replace(tzinfo=timezone.utc))
    if submission is not None:
        return ReviewMessage(**common, kind="submission_review", submission_id=submission.id,
                             outcome="approved" if submission.status == "accepted" else "rejected",
                             reason=submission.reason, meme_id=picture, comment_id=None, text=None)
    if item.review_comment_id is not None:
        assert comment is not None and comment.status != "pending"
        return ReviewMessage(**common, kind="reply_review" if comment.root_id else "comment_review",
                             submission_id=None, outcome=comment.status, reason=comment.reason,
                             meme_id=picture, comment_id=comment.id, text=comment.text)
    assert actor is not None
    if item.liker_id is not None:
        author = person(actor, avatars) if actor.profile_public and actor.likes_public else None
        if item.liked_meme_id is not None:
            return LikeMessage(**common, kind="submission_like", author=author, meme_id=item.liked_meme_id,
                               comment_id=None, text=None)
        assert comment is not None
        return LikeMessage(**common, kind="reply_like" if comment.root_id else "comment_like", author=author,
                           meme_id=comment.meme_id, comment_id=comment.id, text=comment.text)
    assert comment is not None
    return MessageItem(**common, kind="reply" if comment.root_id else "submission", author=person(actor, avatars),
                       meme_id=comment.meme_id, comment_id=comment.id, text=comment.text)


@router.get("", summary="本人消息和未读数，limit=0 仅返回计数")
def inbox(request: Request, before: int | None = Query(None, gt=0, le=2**63 - 1),
          category: Category | None = None, unread_only: bool = False,
          limit: int = Query(20, ge=0, le=50), include_likes: bool = False, include_reviews: bool = False) -> Inbox:
    with auth.transaction(request, write=False) as db:
        owner = auth.current(db, request).id
        query = messages(owner, category, include_likes, include_reviews)
        unseen = query.where(Notification.read_at.is_(None))
        unread = db.scalar(unseen.with_only_columns(func.count(Notification.id)))
        if unread_only:
            query = unseen
        if before:
            query = query.where(Notification.id < before)
        rows = db.execute(query.order_by(Notification.id.desc()).limit(limit + 1)).all() if limit else []
        batch = rows[:limit]
        avatars = active_avatars(db, [author for item, _, author, *_ in batch
                                     if author and (item.comment_id or (author.profile_public and author.likes_public))])
        data = [describe(item, comment, actor, name, submission, picture, avatars)
                for item, comment, actor, name, submission, picture in batch]
        return Inbox(user_id=owner, unread=unread, data=data,
                     next_before=batch[-1][0].id if len(rows) > limit else None)


@router.post("/read", summary="标记一条消息或截至指定消息的全部消息为已读", responses={
    403: {"model": Failure, "description": "请求来源不允许"},
})
def mark_read(change: ReadOne | ReadThrough, request: Request) -> Success:
    with auth.transaction(request) as db:
        owner = auth.current(db, request, write=True).id
        ids = messages(owner, "all") if isinstance(change, ReadOne) else messages(
            owner, change.category, change.include_likes, change.include_reviews)
        ids = ids.with_only_columns(Notification.id)
        if isinstance(change, ReadOne):
            ids = ids.where(Notification.id == change.id)
        else:
            # 只以本人列表里看到的编号为界，保留页面打开后新收到的未读消息。
            if not db.scalar(ids.where(Notification.id == change.through)):
                return Success()
            ids = ids.where(Notification.id <= change.through)
        db.execute(update(Notification).where(Notification.user_id == owner, Notification.id.in_(ids),
                                              Notification.read_at.is_(None))
                   .values(read_at=func.now()).execution_options(synchronize_session=False))
        return Success()
