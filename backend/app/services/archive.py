"""Request-scoped access to the archive. Ordering and cursors follow the v1 contract."""
import base64
import hashlib
import json
import re
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import Select, and_, false, func, or_, select
from sqlalchemy.orm import Session

from app.models import ArchiveItem as Item, MemeTag, Series, Tag, UserLike
from app.schemas.archive import (
    Detail, Facet, Facets, LikeResult, LikeState, MemePage, PageQuery, SearchQuery, Size, Suggestions,
)


class InvalidCursor(Exception):
    pass


class MissingMeme(Exception):
    pass


MAX_ID = 2**63 - 1
SUGGESTED = 8
INVALID_WORD = re.compile(r"[\x00\ud800-\udfff]")


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def cursor_key(query: PageQuery, scope: str) -> str:
    filters = query.model_dump(exclude={"limit", "cursor"})
    if "tag" in filters:
        filters["tag"] = sorted(set(filters["tag"]))
    if filters.get("ask") is None:
        filters.pop("ask", None)  # Cursors of requests without it stay as they were.
    return digest(json.dumps([scope, filters], sort_keys=True))[:16]


def token(key: str, item_id: int) -> str:
    return base64.urlsafe_b64encode(f"{key}:{item_id}".encode()).decode().rstrip("=")


def cursor_id(key: str, value: str) -> int:
    try:
        raw = base64.urlsafe_b64decode(value + "===")
        item_id = int(raw.split(b":", 1)[1])
    except (ValueError, IndexError) as exc:
        raise InvalidCursor from exc
    if value != token(key, item_id):
        raise InvalidCursor
    return item_id


class Archive:
    def __init__(self, db: Session, root: Path, user_id: int | None):
        self.db = db
        self.root = root
        self.user_id = user_id

    def get(self, item_id: int, *, lock: bool = False) -> Item:
        item = self.db.get(Item, item_id, with_for_update=lock) if item_id <= MAX_ID else None
        if item is None or item.deleted_at is not None:
            raise MissingMeme
        return item

    def liked_ids(self, ids: Sequence[int]) -> list[int]:
        if not ids or not self.user_id:
            return []
        liked = set(self.db.scalars(select(UserLike.meme_id).where(
            UserLike.user_id == self.user_id, UserLike.meme_id.in_(ids)
        )))
        return [i for i in ids if i in liked]

    def detail(self, item_id: int) -> Detail:
        return Detail(data=self.get(item_id).as_meme(), liked_ids=self.liked_ids([item_id]))

    def page(self, ordered_ids: Select[tuple[int]], query: PageQuery, scope: str, first: list[int] | None = None) -> MemePage:
        # Only materialize IDs for counting and locating the v1 cursor, then fetch
        # at most 50 records. All queries share the same read snapshot.
        ids = self.db.scalars(ordered_ids).all()
        if first:
            ids = list(dict.fromkeys([*first, *ids]))
        # 模型超时或重新排序时，即使上一页末项仍在，也不能沿用原来的位置。
        key = cursor_key(query, scope if not first else f"{scope}/{json.dumps(first)}")
        start = 0
        if query.cursor:
            try:
                start = ids.index(cursor_id(key, query.cursor)) + 1
            except ValueError as exc:
                raise InvalidCursor from exc
        batch = ids[start:start + query.limit]
        records = {row.id: row.as_meme() for row in self.db.scalars(
            select(Item).where(Item.id.in_(batch))
        )} if batch else {}
        return MemePage(
            data=[records[i] for i in batch], liked_ids=self.liked_ids(batch), total=len(ids),
            next_cursor=token(key, batch[-1]) if start + len(batch) < len(ids) else None,
        )

    def with_hashes(self, hashes: list[str]) -> list[int]:
        """IDs of the pictures on display with these files, in the same order."""
        rows = self.db.execute(select(Item.sha256, Item.id).where(
            Item.sha256.in_(hashes), Item.deleted_at.is_(None)
        )) if hashes else []
        ids = {sha256: item_id for sha256, item_id in rows}
        return [ids[value] for value in hashes if value in ids]

    def search(self, query: SearchQuery, found: list[str] | None = None) -> MemePage:
        """found: file hashes from the search model for query.ask, best first. They come before the rest."""
        stmt = select(Item.id).where(Item.deleted_at.is_(None))
        # Without any other condition, everything would follow. Look for the words themselves instead.
        words = query.q or (None if query.tag or query.series else query.ask)
        if query.series:
            stmt = stmt.where(Item.collection.has(Series.name == query.series))
        for label in sorted(set(query.tag)):
            stmt = stmt.where(Item.labels.any(MemeTag.label.has(Tag.name == label)))
        if words:
            if words.isascii() and words.isdecimal():
                number = int(words)
                stmt = stmt.where(Item.id == number if number <= MAX_ID else false())
            else:
                # 交给同一数据库处理两边的大小写，避免 Python 和数据库按不同规则转换。
                def matches(name):
                    return name.icontains(words, autoescape=True)
                stmt = stmt.where(or_(matches(Item.name), Item.collection.has(matches(Series.name)),
                                      Item.labels.any(MemeTag.label.has(matches(Tag.name)))))
        if query.sort == "likes":
            stmt = stmt.order_by(Item.likes.desc())
        stmt = stmt.order_by(Item.id.asc() if query.sort == "oldest" else Item.id.desc())
        return self.page(stmt, query, "memes", self.with_hashes(found or []))

    def related(self, item_id: int, query: PageQuery) -> MemePage:
        item = self.get(item_id)
        same = and_(Item.series_id.is_not(None), Item.series_id == item.series_id)
        common = select(func.count()).select_from(MemeTag).where(
            MemeTag.meme_id == Item.id, MemeTag.tag_id.in_([link.tag_id for link in item.labels])
        ).scalar_subquery()
        stmt = select(Item.id).where(
            Item.deleted_at.is_(None), Item.id != item_id, or_(same, common > 0)
        ).order_by(same.desc(), common.desc(), Item.likes.desc(), Item.id.desc())
        return self.page(stmt, query, f"related/{item_id}")

    def facets(self, *, series: bool) -> Facets:
        name = Series.name if series else Tag.name
        stmt = select(name, func.count()).select_from(Item).where(Item.deleted_at.is_(None))
        stmt = stmt.join(Item.collection) if series else stmt.join(Item.labels).join(MemeTag.label)
        # Python codepoint order is independent of the PostgreSQL database locale.
        counts = sorted(self.db.execute(stmt.group_by(name)), key=lambda pair: (-pair[1], pair[0]))
        return Facets(data=[Facet(name=label, count=count) for label, count in counts])

    def suggestions(self, typed: str, likely: list[tuple[str, list[str]]]) -> Suggestions:
        """likely: from the search model. Only what finds a picture on display is offered, then names of tags and series."""
        typed = typed.casefold()
        if typed.isascii() and typed.isdecimal():  # An ID.
            return Suggestions(data=[])
        here = set(self.db.scalars(select(Item.sha256).where(
            Item.sha256.in_({value for _, values in likely for value in values}), Item.deleted_at.is_(None)
        ))) if likely else set()
        words = [text.strip() for text, values in likely if not here.isdisjoint(values)]
        names = [facet.name for series in (False, True) for facet in self.facets(series=series).data]
        names = [name for name in names if typed in name.casefold() and name.casefold() != typed]
        names.sort(key=lambda name: not name.casefold().startswith(typed))
        # 纯数字会按图片编号查询，不能作为模型词或同名标签返回。
        valid = (word for word in [*words, *names]
                 if 1 <= len(word) <= 80 and not INVALID_WORD.search(word)
                 and not (word.isascii() and word.isdecimal()))
        return Suggestions(data=list(dict.fromkeys(valid))[:SUGGESTED])

    def favorites(self, query: PageQuery) -> MemePage:
        stmt = select(UserLike.meme_id).join(Item).where(
            UserLike.user_id == self.user_id, Item.deleted_at.is_(None)
        ).order_by(UserLike.created_at.desc(), UserLike.meme_id.desc())
        return self.page(stmt, query, f"me/likes/{self.user_id}")

    def set_like(self, item_id: int, liked: bool) -> LikeResult:
        item = self.get(item_id, lock=True)
        link = self.db.get(UserLike, (self.user_id, item_id))
        if liked and link is None:
            self.db.add(UserLike(user_id=self.user_id, meme_id=item_id, created_at=datetime.now(timezone.utc)))
            item.likes += 1
        elif not liked and link is not None:
            self.db.delete(link)
            item.likes -= 1
        return LikeResult(data=LikeState(id=item_id, likes=item.likes, liked=liked))

    def image(self, item_id: int, size: Size) -> tuple[Path, str]:
        row = self.get(item_id)
        path = self.root / row.media_key(size)
        if not path.is_file() or not path.resolve().is_relative_to(self.root):
            raise MissingMeme
        return path, row.extension
