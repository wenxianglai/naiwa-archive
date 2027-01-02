from datetime import date, datetime, timezone
from typing import Annotated, Literal

from pydantic import (
    AfterValidator, BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, StringConstraints,
    field_validator, model_serializer, model_validator,
)


def valid_text(value: str) -> str:
    if "\x00" in value:
        raise ValueError("无效字符")
    return value


Id = Annotated[int, Field(ge=1)]
Count = Annotated[int, Field(ge=0)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40), AfterValidator(valid_text)]
SearchText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80),
                       AfterValidator(valid_text)]
Size = Literal["320", "640", "original"]
MediaType = Literal["static", "gif"]
MediaRevision = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]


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

    media_type: MediaType = Field("static", description="GIF 按文件格式区分，含单帧。静态图省略媒体扩展字段")
    animated: bool = Field(False, description="仅多帧 GIF 为 true")
    frame_count: int = Field(1, ge=1, le=300)
    duration_ms: int | None = Field(None, ge=0, le=30000, description="GIF 单轮声明时长，不乘循环次数")
    media_revision: MediaRevision | None = Field(
        None, exclude_if=lambda value: value is None, description="请求媒体版本时返回。仅用于核对当前文件，不是历史文件地址",
    )

    @model_validator(mode="after")
    def media_facts(self):
        if self.media_type == "static":
            if self.animated or self.frame_count != 1 or self.duration_ms is not None:
                raise ValueError("静态图不能有动画属性")
        elif self.animated != (self.frame_count > 1) or self.duration_ms is None:
            raise ValueError("GIF 帧数、时长或动画标志无效")
        return self

    @model_serializer(mode="wrap")
    def wire_fields(self, serialize: SerializerFunctionWrapHandler):
        # Preserve the exact v1 keys of a static item, including on mixed pages.
        fields = serialize(self)
        if self.media_type == "static":
            for key in ("media_type", "animated", "frame_count", "duration_ms"):
                fields.pop(key, None)
        return fields

    @field_validator("created_at")
    @classmethod
    def utc_time(cls, value: datetime) -> datetime:
        # SQLite returns naive UTC values. PostgreSQL may use any session timezone.
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


class PageQuery(Contract):
    limit: int = Field(20, ge=1, le=50, description="每页条数")
    cursor: str | None = Field(None, min_length=1, max_length=256, description="上一页的 next_cursor，首页省略")


Sort = Literal["newest", "oldest", "likes", "relevance"]
LikeBound = Annotated[int, Field(ge=0, le=2**31 - 1)]


class SearchQuery(PageQuery):
    media_type: MediaType | None = Field(None, description="gif 含单帧 GIF，static 仅静态图库，省略为全部")
    q: SearchText | None = Field(
        None, description="编号或名称、标签、系列。text 和 hybrid 支持多词 AND、全角及 NW 编号"
    )
    ask: SearchText | None = Field(
        None, description="模型查询原文。legacy 模型优先，hybrid 默认使用 q，text 不调用模型"
    )
    tag: list[Label] = Field(default_factory=list, max_length=10, description="多次传 tag，默认全部匹配")
    series: Label | None = Field(None, description="系列名精确匹配")
    sort: Sort = Field("newest", description="旧版和无词浏览默认 newest。新版有词且省略 sort 时按 relevance 排序")
    mode: Literal["legacy", "text", "hybrid"] = Field("legacy", description="兼容旧版、只查文字、文字与模型合并")
    tag_mode: Literal["all", "any"] = Field("all", description="满足全部或任意一个指定标签")
    exclude_tag: list[Label] = Field(default_factory=list, max_length=10, description="排除包含任意指定标签的图片")
    min_likes: LikeBound | None = Field(None, description="最少点赞数，含边界")
    max_likes: LikeBound | None = Field(None, description="最多点赞数，含边界")
    added_after: date | None = Field(None, description="收录起始日，含当日，北京时间 YYYY-MM-DD")
    added_before: date | None = Field(None, description="收录截止日，含当日，北京时间 YYYY-MM-DD")

    @field_validator("added_after", "added_before", mode="before")
    @classmethod
    def calendar_day(cls, value):
        if isinstance(value, str) and not (len(value) == 10 and value[4] == value[7] == "-"):
            raise ValueError("请使用 YYYY-MM-DD")
        return value

    @model_validator(mode="after")
    def validate_filters(self):
        if self.min_likes is not None and self.max_likes is not None and self.min_likes > self.max_likes:
            raise ValueError("点赞数范围无效")
        if self.added_after and self.added_before and self.added_after > self.added_before:
            raise ValueError("日期范围无效")
        return self

    @property
    def advanced(self) -> bool:
        return self.mode != "legacy" or self.sort == "relevance"



class MemePage(Contract):
    data: list[Meme]
    liked_ids: list[Id] = Field(description="当前页中访客已点赞的 ID")
    total: Count = Field(description="分页前的匹配总数")
    next_cursor: str | None = Field(description="末页为 null")


class ExploreNeighbors(Contract):
    ready_ids: list[Id] | None = Field(default=None, description="重建中已完成比较的静态图编号。GIF 始终可浏览，缺省时无需等待")
    pairs: dict[Id, list[Id]] = Field(description="相似静态图编号对，每对只保存一个方向")
    matched: Count = Field(description="有可用模型特征的在架静态图数")
    total: Count = Field(description="参与排布的在架静态图数，示例图库和 Mock 为 0")


class Detail(Contract):
    data: Meme
    liked_ids: list[Id]


class Facet(Contract):
    name: Label
    count: Count


class Facets(Contract):
    data: list[Facet]


class Category(Facet):
    gif_ids: list[Id] = Field(default_factory=list, exclude_if=lambda ids: not ids, description="封面中的 GIF 编号")
    cover_revisions: dict[Id, MediaRevision] = Field(default_factory=dict, exclude_if=lambda values: not values,
                                                     description="请求媒体版本时返回的封面编号与版本")
    covers: list[Id] = Field(min_length=1, max_length=3, description="封面图片编号，标签一张，系列最多三张")


class Categories(Contract):
    tags: list[Category]
    series: list[Category]


class SuggestQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: SearchText = Field(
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
                    "FORBIDDEN", "RATE_LIMITED", "LOGIN_NAME_TAKEN", "WEAK_PASSWORD", "MEDIA_CHANGED"]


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
