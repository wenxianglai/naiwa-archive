"""Request-scoped access to the archive. Ordering and cursors follow the v1 contract."""
import base64
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import SQLColumnExpression, Select, and_, func, or_, select, tuple_
from sqlalchemy.orm import Session, load_only, raiseload

from app.models import ArchiveItem as Item, MemeTag, Series, Tag, UserLike
from app.schemas.archive import (
    Detail, Facet, Facets, LikeResult, LikeState, MemePage, PageQuery, SearchQuery, Size,
)


class InvalidCursor(Exception):
    pass


class MissingMeme(Exception):
    pass


MAX_ID = 2**63 - 1


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def cursor_key(query: PageQuery, scope: str) -> str:
    filters = query.model_dump(exclude={"limit", "cursor"})
    if "tag" in filters:
        filters["tag"] = sorted(set(filters["tag"]))
    return digest(json.dumps([scope, filters], sort_keys=True))[:16]


def token(key: str, item_id: int) -> str:
    return base64.urlsafe_b64encode(f"{key}:{item_id}".encode()).decode().rstrip("=")


def cursor_id(key: str, value: str) -> int:
    try:
        raw = base64.urlsafe_b64decode(value + "===")
        item_id = int(raw.split(b":", 1)[1])
    except (ValueError, IndexError) as exc:
        raise InvalidCursor from exc
    if not 0 < item_id <= MAX_ID or value != token(key, item_id):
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

    def liked_ids(self, ids: list[int]) -> list[int]:
        if not ids or not self.user_id:
            return []
        liked = set(self.db.scalars(select(UserLike.meme_id).where(
            UserLike.user_id == self.user_id, UserLike.meme_id.in_(ids)
        )))
        return [i for i in ids if i in liked]

    def detail(self, item_id: int) -> Detail:
        return Detail(data=self.get(item_id).as_meme(), liked_ids=self.liked_ids([item_id]))

    def page(self, matches: Select[tuple[Item]], query: PageQuery, scope: str,
             *rank: SQLColumnExpression, oldest: bool = False) -> MemePage:
        key = cursor_key(query, scope)
        keys = (*rank, Item.id)
        stmt = matches
        if query.cursor:
            # v1 游标只保存编号，排序值和匹配条件以本次请求的快照为准。
            item_id = cursor_id(key, query.cursor)
            anchor = self.db.execute(matches.with_only_columns(*keys).where(Item.id == item_id)).one_or_none()
            if anchor is None:
                raise InvalidCursor
            stmt = stmt.where(Item.id > item_id if oldest else tuple_(*keys) < tuple_(*anchor))

        order = [Item.id.asc()] if oldest else [column.desc() for column in keys]
        rows = self.db.scalars(stmt.order_by(*order).limit(query.limit + 1)).all()
        more = len(rows) > query.limit
        batch = rows[:query.limit]
        ids = [row.id for row in batch]
        total = len(batch)
        if query.cursor or more:
            total = self.db.execute(select(func.count()).select_from(matches.subquery())).scalar_one()
        return MemePage(
            data=[row.as_meme() for row in batch], liked_ids=self.liked_ids(ids), total=total,
            next_cursor=token(key, ids[-1]) if more else None,
        )

    def search(self, query: SearchQuery) -> MemePage:
        stmt = select(Item).where(Item.deleted_at.is_(None))
        if query.series:
            stmt = stmt.where(Item.collection.has(Series.name == query.series))
        for label in sorted(set(query.tag)):
            stmt = stmt.where(Item.labels.any(MemeTag.label.has(Tag.name == label)))
        if query.q:
            term = query.q.lower()
            if term.isascii() and term.isdecimal():
                number = int(term)
                stmt = stmt.where(Item.id == number if number <= MAX_ID else False)
            else:
                # Treat '%' and '_' literally on both backends.
                def matches(name):
                    return func.lower(name).contains(term, autoescape=True)
                stmt = stmt.where(or_(matches(Item.name), Item.collection.has(matches(Series.name)),
                                      Item.labels.any(MemeTag.label.has(matches(Tag.name)))))
        if query.sort == "likes":
            return self.page(stmt, query, "memes", Item.likes)
        return self.page(stmt, query, "memes", oldest=query.sort == "oldest")

    def related(self, item_id: int, query: PageQuery) -> MemePage:
        item = self.get(item_id)
        same = and_(Item.series_id.is_not(None), Item.series_id == item.series_id)
        common = select(func.count()).select_from(MemeTag).where(
            MemeTag.meme_id == Item.id, MemeTag.tag_id.in_([link.tag_id for link in item.labels])
        ).scalar_subquery()
        stmt = select(Item).where(
            Item.deleted_at.is_(None), Item.id != item_id, or_(same, common > 0)
        )
        return self.page(stmt, query, f"related/{item_id}", same, common, Item.likes)

    def facets(self, *, series: bool) -> Facets:
        name = Series.name if series else Tag.name
        stmt = select(name, func.count()).select_from(Item).where(Item.deleted_at.is_(None))
        stmt = stmt.join(Item.collection) if series else stmt.join(Item.labels).join(MemeTag.label)
        # Python codepoint order is independent of the PostgreSQL database locale.
        counts = sorted(self.db.execute(stmt.group_by(name)), key=lambda pair: (-pair[1], pair[0]))
        return Facets(data=[Facet(name=label, count=count) for label, count in counts])

    def favorites(self, query: PageQuery) -> MemePage:
        stmt = select(Item).join(UserLike).where(
            UserLike.user_id == self.user_id, Item.deleted_at.is_(None)
        )
        return self.page(stmt, query, f"me/likes/{self.user_id}", UserLike.created_at)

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
        if item_id > MAX_ID:
            raise MissingMeme
        row = self.db.scalar(select(Item).where(Item.id == item_id, Item.deleted_at.is_(None)).options(
            load_only(Item.id, Item.width, Item.height, Item.media_version, Item.extension),
            raiseload("*"),
        ))
        if row is None:
            raise MissingMeme
        path = self.root / row.media_key(size)
        if not path.is_file() or not path.resolve().is_relative_to(self.root):
            raise MissingMeme
        return path, row.extension
