"""Request-scoped access to the archive. Ordering and cursors follow the v1 contract."""
import base64
import hashlib
import json
from pathlib import Path
from secrets import token_urlsafe

from sqlalchemy import Select, and_, func, or_, select, true
from sqlalchemy.orm import Session

from app.models import ArchiveItem as Item, Visitor, VisitorLike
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
    if value != token(key, item_id):
        raise InvalidCursor
    return item_id


def tags_of_item():
    return func.json_each(Item.tag).table_valued("value")


class Archive:
    def __init__(self, db: Session, root: Path, visitor: str | None):
        self.db = db
        self.root = root
        self.visitor = digest(visitor) if visitor else None

    def get(self, item_id: int) -> Item:
        item = self.db.get(Item, item_id) if item_id <= MAX_ID else None
        if item is None:
            raise MissingMeme
        return item

    def liked_ids(self, ids: list[int]) -> list[int]:
        if not ids or not self.visitor:
            return []
        liked = set(self.db.scalars(select(VisitorLike.meme_id).where(
            VisitorLike.visitor_hash == self.visitor, VisitorLike.meme_id.in_(ids)
        )))
        return [i for i in ids if i in liked]

    def detail(self, item_id: int) -> Detail:
        return Detail(data=self.get(item_id).as_meme(), liked_ids=self.liked_ids([item_id]))

    def page(self, ordered_ids: Select, query: PageQuery, scope: str) -> MemePage:
        # Only materialize IDs for counting and locating the v1 cursor, then fetch
        # at most 50 records. All queries share the same SQLite read snapshot.
        ids = self.db.scalars(ordered_ids).all()
        key = cursor_key(query, scope)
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

    def search(self, query: SearchQuery) -> MemePage:
        stmt = select(Item.id)
        if query.series:
            stmt = stmt.where(Item.series == query.series)
        tags = tags_of_item()
        for label in sorted(set(query.tag)):
            stmt = stmt.where(select(1).select_from(tags).where(tags.c.value == label).exists())
        if query.q:
            term = query.q.casefold()
            if term.isascii() and term.isdecimal():
                number = int(term)
                stmt = stmt.where(Item.id == number if number <= MAX_ID else False)
            else:
                # instr treats % and _ as literal characters, unlike SQL LIKE.
                tag_match = select(1).select_from(tags).where(
                    func.instr(func.casefold(tags.c.value), term) > 0
                )
                stmt = stmt.where(or_(func.instr(func.casefold(Item.series), term) > 0, tag_match.exists()))
        if query.sort == "likes":
            stmt = stmt.order_by(Item.likes.desc())
        stmt = stmt.order_by(Item.id.asc() if query.sort == "oldest" else Item.id.desc())
        return self.page(stmt, query, "memes")

    def related(self, item_id: int, query: PageQuery) -> MemePage:
        item = self.get(item_id)
        same = and_(Item.series.is_not(None), Item.series == item.series)
        tags = tags_of_item()
        source = func.json_each(json.dumps(item.tag)).table_valued("value")
        common = select(func.count()).select_from(tags).where(
            tags.c.value.in_(select(source.c.value))
        ).scalar_subquery()
        stmt = select(Item.id).where(Item.id != item_id, or_(same, common > 0)).order_by(
            same.desc(), common.desc(), Item.likes.desc(), Item.id.desc()
        )
        return self.page(stmt, query, f"related/{item_id}")

    def facets(self, *, series: bool) -> Facets:
        tags = tags_of_item()
        name = Item.series if series else tags.c.value
        stmt = select(name, func.count()).select_from(Item)
        if series:
            stmt = stmt.where(Item.series.is_not(None))
        else:
            stmt = stmt.join(tags, true())
        counts = self.db.execute(stmt.group_by(name).order_by(func.count().desc(), name))
        return Facets(data=[Facet(name=label, count=count) for label, count in counts])

    def favorites(self, query: PageQuery) -> MemePage:
        stmt = select(VisitorLike.meme_id).where(
            VisitorLike.visitor_hash == self.visitor
        ).order_by(VisitorLike.meme_id.desc())
        return self.page(stmt, query, "me/likes")

    def set_like(self, item_id: int, liked: bool) -> tuple[LikeResult, str | None]:
        # BEGIN IMMEDIATE in the request transaction serializes the membership
        # check and the counter update, including across different processes.
        item = self.get(item_id)
        new_cookie = None
        if liked and (not self.visitor or self.db.get(Visitor, self.visitor) is None):
            new_cookie = token_urlsafe(24)
            self.visitor = digest(new_cookie)
            self.db.add(Visitor(visitor_hash=self.visitor))
            self.db.flush()
        link = self.db.get(VisitorLike, (self.visitor, item_id)) if self.visitor else None
        if liked and link is None:
            self.db.add(VisitorLike(visitor_hash=self.visitor, meme_id=item_id))
            item.likes += 1
        elif not liked and link is not None:
            self.db.delete(link)
            item.likes -= 1
        return LikeResult(data=LikeState(id=item_id, likes=item.likes, liked=liked)), new_cookie

    def image(self, item_id: int, size: Size) -> tuple[Path, str]:
        row = self.get(item_id)
        path = self.root / row.media_key(size)
        if not path.is_file() or not path.resolve().is_relative_to(self.root):
            raise MissingMeme
        return path, row.extension
