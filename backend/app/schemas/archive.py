from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Id = Annotated[int, Field(ge=1)]
Count = Annotated[int, Field(ge=0)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Size = Literal["320", "640", "original"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Meme(Contract):
    id: Id
    tag: list[Label]
    series: Label | None
    likes: Count
    name: Label | None = Field(description="图片名称，未命名时返回 null")
    width: int = Field(gt=0, description="原图按显示方向计算的宽度（px）")
    height: int = Field(gt=0, description="原图按显示方向计算的高度（px）")
    created_at: datetime = Field(description="首次收录时间（UTC），替换原图时保留")

    @field_validator("created_at")
    @classmethod
    def utc_time(cls, value: datetime) -> datetime:
        # SQLite returns naive UTC values. PostgreSQL may use any session timezone.
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


class PageQuery(Contract):
    limit: int = Field(20, ge=1, le=50, description="每页条数")
    cursor: str | None = Field(None, min_length=1, max_length=256, description="上一页的 next_cursor，首页省略")


class SearchQuery(PageQuery):
    q: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] | None = Field(
        None, description="编号精确查询，或图片名称、标签和系列名子串查询"
    )
    ask: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] | None = Field(
        None, description="访客写的原话。搜索模型找到的图片排在最前面，符合其他条件的跟在后面"
    )
    tag: list[Label] = Field(default_factory=list, max_length=10, description="多次传 tag，全部匹配")
    series: Label | None = Field(None, description="系列名精确匹配")
    sort: Literal["newest", "oldest", "likes"] = Field("newest", description="最新、最早或点赞降序")


class MemePage(Contract):
    data: list[Meme]
    liked_ids: list[Id] = Field(description="当前页中访客已点赞的 ID")
    total: Count = Field(description="分页前的匹配总数")
    next_cursor: str | None = Field(description="末页为 null")


class Detail(Contract):
    data: Meme
    liked_ids: list[Id]


class Facet(Contract):
    name: Label
    count: Count


class Facets(Contract):
    data: list[Facet]


class SuggestQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] = Field(
        description="搜索框里现在的文字。可以是没打完的词、拼音或拼音首字母"
    )


class Suggestions(Contract):
    data: list[str] = Field(description="访客可能要写的搜索，最可能的在前。每个都找得到图片")


class LikeState(Contract):
    id: Id
    liked: bool
    likes: Count


class LikeResult(Contract):
    data: LikeState


ErrorCode = Literal["NOT_FOUND", "INVALID_ARGUMENT", "INVALID_CURSOR", "METHOD_NOT_ALLOWED", "INTERNAL_ERROR",
                    "AUTH_REQUIRED", "INVALID_CREDENTIALS", "INVALID_RECOVERY", "INVALID_AVATAR",
                    "FORBIDDEN", "RATE_LIMITED", "LOGIN_NAME_TAKEN"]


class Error(Contract):
    code: ErrorCode
    message: str


class MergeError(Contract):
    code: Literal["MEME_MERGED"]
    message: str
    target_id: Id


class MergeFailure(Contract):
    error: MergeError


class Failure(Contract):
    error: Error
