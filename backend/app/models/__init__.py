"""Relational storage for the archive and accounts."""
from datetime import datetime
from hashlib import sha256

from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import JSON, BigInteger, CheckConstraint, DateTime, Float, ForeignKey, Identity, Index, Integer, String, UniqueConstraint, false, func, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.schemas.archive import MediaType, Meme, Size
from app.services.media import Extension, MediaFile, media_name, resolve_media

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
        Index("ix_memes_visible_rank", "likes", "id",
              postgresql_where=text("deleted_at IS NULL AND merged_into_id IS NULL")),
        CheckConstraint("legacy_likes >= 0 AND legacy_likes <= likes", name="ck_legacy_likes"),
        CheckConstraint("merged_into_id IS NULL OR (merged_into_id <> id AND deleted_at IS NULL)", name="ck_alias"),
        CheckConstraint("NOT review_pending OR deleted_at IS NOT NULL", name="ck_review_hidden"),
        CheckConstraint("likes >= 0", name="ck_likes"),
        CheckConstraint("width > 0 AND height > 0 AND file_size > 0", name="ck_dimensions"),
        CheckConstraint("extension IN ('jpg', 'png', 'gif')", name="ck_extension"),
        CheckConstraint("""
            (extension <> 'gif' AND frame_count = 1 AND duration_ms IS NULL)
            OR (extension = 'gif' AND frame_count BETWEEN 1 AND 300
                AND duration_ms IS NOT NULL AND duration_ms BETWEEN 0 AND 30000
                AND file_size <= 10485760 AND width <= 1920 AND height <= 1920
                AND CAST(width AS BIGINT) * height <= 100000000 / NULLIF(frame_count, 0))
        """, name="ck_media_frames"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(ID, Identity(start=1), primary_key=True)
    name: Mapped[str | None] = mapped_column(String(40))
    contributor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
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
    extension: Mapped[Extension] = mapped_column(String(3))
    frame_count: Mapped[int] = mapped_column(server_default="1")
    duration_ms: Mapped[int | None]
    width: Mapped[int]
    height: Mapped[int]
    media_version: Mapped[str | None] = mapped_column(String(32))
    file_size: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_pending: Mapped[bool] = mapped_column(server_default=false())

    @property
    def tag(self) -> list[str]:
        return [link.label.name for link in self.labels]

    @property
    def series(self) -> str | None:
        return self.collection.name if self.collection else None

    @property
    def media_revision(self) -> str:
        # Old imports can lack media_version. Bind the logical ID, local owner/version
        # and content-addressed object to one token, independent of likes or edits.
        original = media_name(self.media_owner_id or self.id, self.media_version, self.extension)
        identity = f"{self.id}:{original}:{self.sha256}"
        return sha256(identity.encode()).hexdigest()[:32]

    def as_meme(self, tags: list[str] | None = None, *, revisions: bool = False) -> Meme:
        return Meme(id=self.id, tag=self.tag if tags is None else tags, series=self.series, likes=self.likes,
                    name=self.name, width=self.width, height=self.height, created_at=self.created_at,
                    media_type=self.media_type, animated=self.animated,
                    media_revision=self.media_revision if revisions else None,
                    frame_count=self.frame_count, duration_ms=self.duration_ms)

    @classmethod
    def visible(cls, media_type: MediaType | None = None):
        visible = cls.deleted_at.is_(None) & cls.merged_into_id.is_(None)
        if media_type is None:
            return visible
        return visible & (cls.extension == "gif" if media_type == "gif" else cls.extension != "gif")

    @property
    def media_type(self) -> MediaType:
        return "gif" if self.extension == "gif" else "static"

    @property
    def animated(self) -> bool:
        return self.extension == "gif" and self.frame_count > 1

    def media_file(self, size: Size) -> MediaFile:
        return resolve_media(self.extension, self.width, self.height, size)

    def media_key(self, size: Size) -> str:
        file = self.media_file(size)
        name = media_name(self.media_owner_id or self.id, self.media_version, file.extension)
        return f"{file.size}/{name}"

    def r2_key(self, size: Size) -> str:
        file = self.media_file(size)
        return f"archive/{self.sha256}/{file.size}.{file.extension}"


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
    bio: Mapped[str] = mapped_column(String(80), server_default="")
    profile_public: Mapped[bool] = mapped_column(server_default=false())
    likes_public: Mapped[bool] = mapped_column(server_default=false())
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


class Comment(Created, Base):
    __tablename__ = "comments"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_comment_status"),
        Index("ix_comments_picture", "meme_id", "root_id", "id"),
        Index("ix_comments_review", "status", "id"),
        {"sqlite_autoincrement": True},
    )
    id: Mapped[int] = mapped_column(ID, Identity(start=1), primary_key=True)
    meme_id: Mapped[int] = mapped_column(ForeignKey("memes.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # 回复在主评论下平铺，另记实际回复对象。删除一条回复不影响同楼其他回复。
    root_id: Mapped[int | None] = mapped_column(ID, ForeignKey("comments.id", ondelete="CASCADE"), index=True)
    reply_to_id: Mapped[int | None] = mapped_column(ID, ForeignKey("comments.id", ondelete="SET NULL"), index=True)
    text: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(12))
    reason: Mapped[str | None] = mapped_column(String(120))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CommentVote(Base):
    __tablename__ = "comment_votes"
    __table_args__ = (CheckConstraint("choice IN ('up', 'down')", name="ck_comment_vote"),)
    comment_id: Mapped[int] = mapped_column(ForeignKey("comments.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    choice: Mapped[str] = mapped_column(String(4))


class Notification(Created, Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("comment_id", name="uq_notifications_comment"),
        UniqueConstraint("liked_meme_id", "liker_id", name="uq_notifications_meme_like"),
        UniqueConstraint("liked_comment_id", "liker_id", name="uq_notifications_comment_like"),
        UniqueConstraint("review_comment_id", name="uq_notifications_review_comment"),
        UniqueConstraint("review_submission_id", name="uq_notifications_review_submission"),
        CheckConstraint(
            "((CASE WHEN comment_id IS NOT NULL THEN 1 ELSE 0 END) + "
            "(CASE WHEN review_comment_id IS NOT NULL THEN 1 ELSE 0 END) + "
            "(CASE WHEN review_submission_id IS NOT NULL THEN 1 ELSE 0 END) + "
            "(CASE WHEN liked_meme_id IS NOT NULL THEN 1 ELSE 0 END) + "
            "(CASE WHEN liked_comment_id IS NOT NULL THEN 1 ELSE 0 END) = 1) AND "
            "((liker_id IS NOT NULL) = (liked_meme_id IS NOT NULL OR liked_comment_id IS NOT NULL)) AND "
            "(liker_id IS NULL OR liker_id <> user_id)",
            name="ck_notification_target"),
        Index("ix_notifications_user_id", "user_id", "id"),
        {"sqlite_autoincrement": True},
    )
    id: Mapped[int] = mapped_column(ID, Identity(start=1), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    comment_id: Mapped[int | None] = mapped_column(ForeignKey("comments.id", ondelete="CASCADE"))
    liker_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    liked_meme_id: Mapped[int | None] = mapped_column(ForeignKey("memes.id", ondelete="CASCADE"))
    liked_comment_id: Mapped[int | None] = mapped_column(ForeignKey("comments.id", ondelete="CASCADE"))
    review_comment_id: Mapped[int | None] = mapped_column(ForeignKey("comments.id", ondelete="CASCADE"))
    review_submission_id: Mapped[int | None] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Submission(Created, Base):
    __tablename__ = "submissions"
    __table_args__ = (
        CheckConstraint("(status = 'pending' AND payload IS NOT NULL AND reviewed_at IS NULL AND meme_id IS NULL) OR "
                        "(status = 'accepted' AND payload IS NULL AND reviewed_at IS NOT NULL AND meme_id IS NOT NULL) OR "
                        "(status = 'rejected' AND payload IS NULL AND reviewed_at IS NOT NULL AND meme_id IS NULL)",
                        name="ck_submission_review"),
        Index("ix_submissions_user_id", "user_id", "id"),
        Index("ix_submissions_status", "status", "id"),
        {"sqlite_autoincrement": True},
    )
    id: Mapped[int] = mapped_column(ID, Identity(start=1), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(12))
    source_digest: Mapped[str] = mapped_column(String(64))
    digest: Mapped[str] = mapped_column(String(64))
    payload: Mapped[bytes | None] = mapped_column(deferred=True)
    thumbnail: Mapped[bytes | None] = mapped_column(deferred=True)
    width: Mapped[int]
    height: Mapped[int]
    meme_id: Mapped[int | None] = mapped_column(ForeignKey("memes.id"))
    reason: Mapped[str | None] = mapped_column(String(120))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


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
