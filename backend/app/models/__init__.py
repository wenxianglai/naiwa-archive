"""Relational storage for the archive and accounts."""
from datetime import datetime
from typing import Literal

from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import JSON, BigInteger, CheckConstraint, DateTime, Float, ForeignKey, Identity, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.schemas.archive import Meme, Size

ID = BigInteger().with_variant(Integer, "sqlite")


class Base(DeclarativeBase):
    pass


class Created:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Tag(Created, Base):
    __tablename__ = "tags"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40), unique=True)


class Series(Created, Base):
    __tablename__ = "series"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40), unique=True)


class MemeTag(Base):
    __tablename__ = "meme_tags"
    meme_id: Mapped[int] = mapped_column(ForeignKey("memes.id", ondelete="CASCADE"), primary_key=True)
    tag_id: Mapped[int] = mapped_column(ForeignKey("tags.id"), primary_key=True, index=True)
    position: Mapped[int]
    label: Mapped[Tag] = relationship(lazy="joined")


class ArchiveItem(Created, Base):
    __tablename__ = "memes"
    __table_args__ = (
        CheckConstraint("legacy_likes >= 0 AND legacy_likes <= likes", name="ck_legacy_likes"),
        CheckConstraint("merged_into_id IS NULL OR (merged_into_id <> id AND deleted_at IS NULL)", name="ck_alias"),
        CheckConstraint("likes >= 0", name="ck_likes"),
        CheckConstraint("width > 0 AND height > 0 AND file_size > 0", name="ck_dimensions"),
        CheckConstraint("extension IN ('jpg', 'png')", name="ck_extension"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(ID, Identity(start=1), primary_key=True)
    name: Mapped[str | None] = mapped_column(String(40))
    series_id: Mapped[int | None] = mapped_column(ForeignKey("series.id"), index=True)
    collection: Mapped[Series | None] = relationship(lazy="selectin")
    labels: Mapped[list[MemeTag]] = relationship(
        order_by=MemeTag.position, lazy="selectin", cascade="all, delete-orphan"
    )
    likes: Mapped[int] = mapped_column(server_default="0")
    legacy_likes: Mapped[int] = mapped_column(server_default="0")
    merged_into_id: Mapped[int | None] = mapped_column(ForeignKey("memes.id"), index=True)
    media_owner_id: Mapped[int | None] = mapped_column(ForeignKey("memes.id"))
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    extension: Mapped[Literal["jpg", "png"]] = mapped_column(String(3))
    width: Mapped[int]
    height: Mapped[int]
    media_version: Mapped[str | None] = mapped_column(String(32))
    file_size: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def tag(self) -> list[str]:
        return [link.label.name for link in self.labels]

    @property
    def series(self) -> str | None:
        return self.collection.name if self.collection else None

    def as_meme(self) -> Meme:
        return Meme.model_validate(self, from_attributes=True)

    @classmethod
    def visible(cls):
        return cls.deleted_at.is_(None) & cls.merged_into_id.is_(None)

    def media_key(self, size: Size) -> str:
        folder = "original" if size == "original" or max(self.width, self.height) <= int(size) else size
        suffix = f"-{self.media_version}" if self.media_version else ""
        return f"{folder}/{self.media_owner_id or self.id}{suffix}.{self.extension}"

    def r2_key(self, size: Size) -> str:
        folder = self.media_key(size).partition("/")[0]
        return f"archive/{self.sha256}/{folder}.{self.extension}"


class SimilarMeme(Base):
    """离线计算的相似图片，位置从 0 开始，最相似的排在前面。"""
    __tablename__ = "similar_memes"
    meme_id: Mapped[int] = mapped_column(ForeignKey("memes.id", ondelete="CASCADE"), primary_key=True)
    similar_id: Mapped[int] = mapped_column(ForeignKey("memes.id", ondelete="CASCADE"), primary_key=True, index=True)
    position: Mapped[int]


class DuplicateCandidate(Base):
    """A decision belongs to two specific versions of an ordered pair of archive IDs."""
    __tablename__ = "duplicate_candidates"
    __table_args__ = (
        UniqueConstraint("a_id", "b_id", "a_digest", "b_digest", name="uq_duplicate_images"),
        CheckConstraint("a_id < b_id", name="ck_duplicate_order"),
        CheckConstraint("score >= 0 AND score <= 1", name="ck_duplicate_score"),
        CheckConstraint("status IN ('pending','dismissed','deferred','confirmed')", name="ck_duplicate_status"),
        Index("ix_duplicate_review", "active", "status", "score", "id"),
    )
    id: Mapped[int] = mapped_column(ID, Identity(start=1), primary_key=True)
    a_id: Mapped[int] = mapped_column(ForeignKey("memes.id", ondelete="CASCADE"))
    b_id: Mapped[int] = mapped_column(ForeignKey("memes.id", ondelete="CASCADE"))
    a_digest: Mapped[str] = mapped_column(String(64))
    b_digest: Mapped[str] = mapped_column(String(64))
    model_version: Mapped[str]
    score: Mapped[float] = mapped_column(Float)
    active: Mapped[bool]
    status: Mapped[str] = mapped_column(String(16))
    revision: Mapped[str] = mapped_column(String(32))
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RestoreSource(Base):
    __tablename__ = "restore_sources"
    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    meme_id: Mapped[int] = mapped_column(ForeignKey("memes.id", ondelete="CASCADE"), index=True)


class Avatar(Base):
    __tablename__ = "avatars"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40))
    filename: Mapped[str] = mapped_column(unique=True)
    is_active: Mapped[bool] = mapped_column(server_default="true")
    sort_order: Mapped[int] = mapped_column(server_default="0")


class User(Created, Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("login_name", name="uq_users_login_name"), {"sqlite_autoincrement": True})
    id: Mapped[int] = mapped_column(ID, Identity(start=1), primary_key=True)
    username: Mapped[str] = mapped_column(String(20))
    login_name: Mapped[str | None] = mapped_column(String(20))
    avatar_id: Mapped[int | None] = mapped_column(ForeignKey("avatars.id"))
    custom_avatar: Mapped[str | None] = mapped_column(String(64))
    password_hash: Mapped[str]
    recovery_code_hash: Mapped[str | None]
    role: Mapped[str] = mapped_column(String(20), server_default="user")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Visitor(Base):
    __tablename__ = "visitors"
    visitor_hash: Mapped[str] = mapped_column(String(64), primary_key=True)


class VisitorLike(Base):
    __tablename__ = "visitor_likes"
    visitor_hash: Mapped[str] = mapped_column(
        ForeignKey("visitors.visitor_hash", ondelete="CASCADE"), primary_key=True
    )
    meme_id: Mapped[int] = mapped_column(
        ForeignKey("memes.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class UserSession(Created, Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class AuthThrottle(Base):
    __tablename__ = "auth_throttles"
    bucket_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempts: Mapped[int]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class UserLike(Created, Base):
    __tablename__ = "user_likes"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    meme_id: Mapped[int] = mapped_column(
        ForeignKey("memes.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class MemeMerge(Created, Base):
    __tablename__ = "meme_merges"
    __table_args__ = (
        CheckConstraint("source_id <> target_id", name="ck_merge_distinct"),
        Index("ix_merge_stack", "target_id", "undone_at", "id"),
    )
    id: Mapped[int] = mapped_column(ID, Identity(start=1), primary_key=True)
    target_id: Mapped[int] = mapped_column(ForeignKey("memes.id"))
    source_id: Mapped[int] = mapped_column(ForeignKey("memes.id"), index=True)
    candidate_id: Mapped[int | None] = mapped_column(ForeignKey("duplicate_candidates.id", ondelete="SET NULL"))
    operation_id: Mapped[str] = mapped_column(String(80), unique=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    snapshot: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    undo_operation_id: Mapped[str | None] = mapped_column(String(80), unique=True)
    undo_hash: Mapped[str | None] = mapped_column(String(64))
    undone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MergeLike(Base):
    """Only unchanged votes need provenance. A real unlike removes it from every active layer."""
    __tablename__ = "meme_merge_likes"
    merge_id: Mapped[int] = mapped_column(ForeignKey("meme_merges.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    target_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
