"""Phase 0 单进程内存数据。路由只依赖此处的读取和点赞操作。"""
import base64
import hashlib
import json
from collections import Counter
from pathlib import Path

from pydantic import TypeAdapter

from app.schemas.archive import Facet, Facets, LikeResult, LikeState, Meme, MemePage, PageQuery, SearchQuery


class InvalidCursor(Exception):
    pass


class MissingMeme(Exception):
    pass


def matches(item: Meme, query: SearchQuery) -> bool:
    if query.series and item.series != query.series:
        return False
    if not set(query.tag).issubset(item.tag):
        return False
    if query.q is None:
        return True
    term = query.q.casefold()
    if term.isascii() and term.isdecimal():
        return item.id == int(term)
    return any(term in label.casefold() for label in [*item.tag, item.series or ""])


def facets(labels) -> Facets:
    pairs = sorted(Counter(labels).items(), key=lambda p: (-p[1], p[0]))
    return Facets(data=[Facet(name=k, count=v) for k, v in pairs])


class MockArchive:
    def __init__(self):
        records = TypeAdapter(list[Meme]).validate_json(Path(__file__).with_name("seed.json").read_bytes())
        self.items = {item.id: item for item in records}
        self.visitors: dict[str, set[int]] = {}

    def get(self, item_id: int) -> Meme:
        if item_id not in self.items:
            raise MissingMeme
        return self.items[item_id]

    def search(self, query: SearchQuery) -> list[Meme]:
        rows = [item for item in self.items.values() if matches(item, query)]
        if query.sort == "likes":
            return sorted(rows, key=lambda m: (-m.likes, -m.id))
        return sorted(rows, key=lambda m: m.id, reverse=query.sort == "newest")

    def related(self, item_id: int) -> list[Meme]:
        item = self.get(item_id)
        ranked = []
        for other in self.items.values():
            if item_id == other.id:
                continue
            same = item.series is not None and item.series == other.series
            overlap = len(set(item.tag).intersection(other.tag))
            if same or overlap:
                ranked.append((same, overlap, other.likes, other.id))
        return [self.items[row[-1]] for row in sorted(ranked, reverse=True)]

    def set_like(self, item_id: int, visitor: str, liked: bool) -> LikeResult:
        item = self.get(item_id)
        ids = self.visitors.get(visitor, set())
        if liked and item_id not in ids:
            self.visitors.setdefault(visitor, ids).add(item_id)
            item.likes += 1
        elif not liked and item_id in ids:
            ids.remove(item_id)
            item.likes -= 1
        return LikeResult(data=LikeState(id=item_id, likes=item.likes, liked=liked))


def page(rows: list[Meme], query: PageQuery, liked: set[int], scope: str) -> MemePage:
    # A cursor identifies the last record and the query that produced it.
    filters = query.model_dump(exclude={"limit", "cursor"})
    if "tag" in filters:
        filters["tag"] = sorted(set(filters["tag"]))
    key = json.dumps([scope, filters], sort_keys=True).encode()
    fingerprint = hashlib.sha256(key).hexdigest()[:16]

    def token(item: Meme) -> str:
        return base64.urlsafe_b64encode(f"{fingerprint}:{item.id}".encode()).decode().rstrip("=")

    start = 0
    if query.cursor is not None:
        for position, item in enumerate(rows, start=1):
            if token(item) == query.cursor:
                start = position
                break
        else:
            raise InvalidCursor
    batch = rows[start:start + query.limit]
    return MemePage(
        data=batch,
        liked_ids=[item.id for item in batch if item.id in liked],
        total=len(rows),
        next_cursor=token(batch[-1]) if start + len(batch) < len(rows) else None,
    )
