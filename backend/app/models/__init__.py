"""SQLAlchemy models. The v1 response schema remains independent of storage metadata."""
from typing import Literal

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.schemas.archive import Meme, Size


class Base(DeclarativeBase):
    pass


class ArchiveItem(Base):
    __tablename__ = "memes"
    __table_args__ = (
        CheckConstraint("likes >= 0", name="ck_likes"),
        CheckConstraint("width > 0 AND height > 0", name="ck_dimensions"),
        CheckConstraint("extension IN ('jpg', 'png')", name="ck_extension"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tag: Mapped[list[str]] = mapped_column(JSON, default=list)
    series: Mapped[str | None] = mapped_column(String(40))
    likes: Mapped[int] = mapped_column(server_default="0")

    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    extension: Mapped[Literal["jpg", "png"]] = mapped_column(String(3))
    width: Mapped[int]
    height: Mapped[int]

    def as_meme(self) -> Meme:
        return Meme.model_validate(self, from_attributes=True)

    def media_key(self, size: Size) -> str:
        folder = "original" if size == "original" or max(self.width, self.height) <= int(size) else size
        return f"{folder}/{self.id}.{self.extension}"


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
