"""主页、图片详情和头像共用公开条件。在同一次读取中检查权限并取图。"""
from datetime import timezone

from sqlalchemy import func, literal, select, tuple_
from sqlalchemy.orm import Session, aliased

from app.models import ArchiveItem as Item, Avatar, Comment, User, UserLike
from app.schemas.profiles import (
    PicturePeople, ProfileComment, ProfileEvent, ProfilePage, ProfileQuery, PublicPerson, PublicProfile,
)
from app.services.accounts import AccountError
from app.services.archive import Archive, InvalidCursor, cursor_id, cursor_key, token


def visible():
    return User.deleted_at.is_(None) & User.profile_public.is_(True)


def public_user(db: Session, user_id: int) -> User:
    user = db.scalar(select(User).where(User.id == user_id, visible()))
    if not user:
        raise AccountError(404, "NOT_FOUND", "主页不存在或未公开")
    return user


def person(user: User, avatars: set[int]) -> PublicPerson:
    return PublicPerson(id=user.id, nickname=user.username, has_custom_avatar=bool(user.custom_avatar),
                        avatar_id=user.avatar_id if user.avatar_id in avatars else None)


def active_avatars(db: Session, users: list[User]) -> set[int]:
    ids = {user.avatar_id for user in users if user.avatar_id is not None}
    return set(db.scalars(select(Avatar.id).where(Avatar.id.in_(ids), Avatar.is_active))) if ids else set()


def picture_people(store: Archive, item_id: int) -> PicturePeople:
    item = store.get(item_id)
    db = store.db
    author = db.scalar(select(User).where(User.id == item.contributor_id, visible())) if item.contributor_id else None
    likers = list(db.scalars(
        select(User).join(UserLike, UserLike.user_id == User.id)
        .where(UserLike.meme_id == item_id, visible(), User.likes_public.is_(True))
        .order_by(UserLike.created_at.desc(), User.id.desc()).limit(8)
    ))
    avatars = active_avatars(db, likers + ([author] if author else []))
    return PicturePeople(contributor=person(author, avatars) if author else None,
                         likers=[person(user, avatars) for user in likers])


def profile_page(store: Archive, user_id: int, query: ProfileQuery) -> ProfilePage:
    db = store.db
    user = public_user(db, user_id)
    if query.tab == "like" and not user.likes_public:
        raise AccountError(404, "NOT_FOUND", "喜欢列表未公开")

    # 投稿和点赞各以图片编号为键，发言用评论编号，同一张图下的多次回复各占一个位置。
    def event(picture, at, kind, identity):
        return select(picture.label("picture"), at.label("at"), literal(kind).label("kind"),
                      identity.label("event_id"))

    posts = event(Item.id, Item.created_at, "p", Item.id).where(Item.contributor_id == user.id, Item.visible())
    likes = event(UserLike.meme_id, UserLike.created_at, "l", UserLike.meme_id).join(
        Item, Item.id == UserLike.meme_id).where(UserLike.user_id == user.id, Item.visible())
    post_count, received = db.execute(posts.with_only_columns(func.count(Item.id), func.sum(Item.likes))).one()
    like_count = db.scalar(likes.with_only_columns(func.count(UserLike.meme_id))) if user.likes_public else None
    profile = PublicProfile(**person(user, active_avatars(db, [user])).model_dump(), bio=user.bio,
                            posts=post_count, received=received or 0, likes=like_count)

    events = likes if query.tab == "like" else posts
    if query.tab == "feed":
        extra = [likes] if user.likes_public else []
        if query.include_comments:
            extra.append(event(Comment.meme_id, Comment.created_at, "c", Comment.id).join(
                Item, Item.id == Comment.meme_id).where(
                Comment.user_id == user.id, Comment.status == "approved", Item.visible()))
        if extra:
            events = posts.union_all(*extra)
    source = events.subquery()
    at, picture, kind, identity = source.c.at, source.c.picture, source.c.kind, source.c.event_id
    ordering = (at, picture, kind, identity)
    statement = select(Item, at, kind, identity, store.liked_expression()).join_from(source, Item, Item.id == picture)
    key = cursor_key(query, f"profile/{user.id}/{user.likes_public}")
    if query.cursor:
        prefix = query.cursor[0]
        if prefix not in ("p", "l", "c"):
            raise InvalidCursor
        anchor_id = cursor_id(key + prefix, query.cursor[1:])
        # 直接比较库中的时间，避免 SQLite 整秒时间经 Python 回写后多出小数位，重复上一页。
        anchor = select(*ordering).where(identity == anchor_id, kind == prefix).correlate(None)
        if not db.scalar(select(anchor.exists())):
            raise InvalidCursor
        statement = statement.where(tuple_(*ordering) < anchor.scalar_subquery())

    rows = db.execute(statement.order_by(*(column.desc() for column in ordering)).limit(query.limit + 1)).all()
    batch = rows[:query.limit]
    after = None
    if len(rows) > query.limit:
        _, _, prefix, last_id, _ = batch[-1]
        after = prefix + token(key + prefix, last_id)

    ids = [event_id for _, _, code, event_id, _ in batch if code == "c"]
    comments = {}
    if ids:
        target = aliased(Comment)
        comments = {row.id: (row, name) for row, name in db.execute(
            select(Comment, User.username)
            .outerjoin(target, (target.id == Comment.reply_to_id) & (target.status == "approved"))
            .outerjoin(User, User.id == target.user_id)
            .where(Comment.id.in_(ids), Comment.status == "approved")
        )}
    data: list[ProfileEvent | ProfileComment] = []
    liked_ids: dict[int, None] = {}
    for item, when, code, event_id, liked in batch:
        time = when.astimezone(timezone.utc) if when.tzinfo else when.replace(tzinfo=timezone.utc)
        if code == "c":
            if event_id not in comments:
                continue
            row, name = comments[event_id]
            data.append(ProfileComment(kind="comment", picture=item.as_meme(), at=time,
                                       comment_id=row.id, text=row.text, is_reply=row.root_id is not None,
                                       reply_to=name))
        else:
            data.append(ProfileEvent(kind="post" if code == "p" else "like", picture=item.as_meme(), at=time))
        if liked:
            liked_ids[item.id] = None
    return ProfilePage(profile=profile, data=data, next_cursor=after, liked_ids=list(liked_ids))
