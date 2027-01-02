"""公开资料仅包含本人同意展示的字段。"""
from datetime import datetime
from typing import Literal

from app.schemas.archive import Contract, Count, Id, Meme, PageQuery


class PublicPerson(Contract):
    id: Id
    nickname: str
    avatar_id: Id | None
    has_custom_avatar: bool


class PicturePeople(Contract):
    contributor: PublicPerson | None
    likers: list[PublicPerson]


class ProfileQuery(PageQuery):
    tab: Literal["feed", "post", "like"] = "feed"
    include_comments: bool = False


class PublicProfile(PublicPerson):
    bio: str
    posts: Count
    received: Count
    likes: Count | None


class ProfileEvent(Contract):
    kind: Literal["post", "like"]
    at: datetime
    picture: Meme


class ProfileComment(Contract):
    kind: Literal["comment"]
    at: datetime
    picture: Meme
    comment_id: Id
    text: str
    is_reply: bool
    reply_to: str | None


class ProfilePage(Contract):
    profile: PublicProfile
    data: list[ProfileEvent | ProfileComment]
    liked_ids: list[Id]
    next_cursor: str | None
