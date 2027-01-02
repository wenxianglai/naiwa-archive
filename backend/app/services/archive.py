"""Request-scoped access to the archive. Ordering and cursors follow the v1 contract."""
import base64
import hashlib
import json
from collections.abc import Collection
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import JSON, SQLColumnExpression, Select, and_, case, delete, false, func, literal, or_, select, tuple_
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.orm import Session, joinedload, load_only, raiseload

from app.models import ArchiveItem as Item, MemeMerge, MergeLike, MemeTag, Series, SimilarMeme, Tag, UserLike
from app.services import search as search_engine
from app.services.gif import check_cover_file
from app.schemas.archive import (
    Categories, Category, Detail, Facet, Facets, LikeResult, LikeState, MemePage, PageQuery, SearchQuery, Size, Suggestions,
)


class InvalidCursor(Exception):
    pass


class MergedMeme(Exception):
    def __init__(self, target_id: int):
        self.target_id = target_id


class MissingMeme(Exception):
    pass


class MediaChanged(Exception):
    pass


MAX_ID = 2**63 - 1
SUGGESTED = 8
MOST_TOPICS = 40


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def cursor_key(query: PageQuery, scope: str) -> str:
    filters = query.model_dump(mode="json", exclude={"limit", "cursor"})
    if isinstance(query, SearchQuery):
        # Preserve the exact pre-Search-Core fingerprint when all extensions are off.
        for field in ("tag", "exclude_tag"):
            filters[field] = sorted(set(filters[field]))
        for field in ("media_type", "mode", "tag_mode", "exclude_tag", "min_likes", "max_likes", "added_after", "added_before"):
            if filters[field] == SearchQuery.model_fields[field].get_default(call_default_factory=True):
                del filters[field]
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
    if not 0 < item_id <= MAX_ID or value != token(key, item_id):
        raise InvalidCursor
    return item_id


def ordered_tags(db: Session):
    """One ordered list per picture, without materializing a link object per tag."""
    tags = (select(Tag.name).join(MemeTag, MemeTag.tag_id == Tag.id)
            .where(MemeTag.meme_id == Item.id).correlate(Item))
    if db.get_bind().dialect.name == "postgresql":
        names = func.array_agg(aggregate_order_by(Tag.name, MemeTag.position))
        return tags.with_only_columns(names).scalar_subquery()
    ordered = tags.order_by(MemeTag.position).subquery()
    return select(func.json_group_array(ordered.c.name, type_=JSON)).scalar_subquery()


def media_rows(db: Session, ids: Collection[int]) -> dict[int, Item]:
    rows = db.scalars(select(Item).where(Item.id.in_(ids), Item.deleted_at.is_(None)).options(
        load_only(Item.id, Item.width, Item.height, Item.media_version, Item.extension,
                  Item.media_owner_id, Item.merged_into_id, Item.sha256, Item.frame_count, Item.duration_ms),
        raiseload("*"),
    ))
    return {row.id: row for row in rows}


def require_media(row: Item | None, revision: str | None = None) -> Item:
    if row is None:
        raise MissingMeme
    if row.merged_into_id is not None:
        raise MergedMeme(row.merged_into_id)
    if revision is not None and revision != row.media_revision:
        raise MediaChanged
    return row


class Archive:
    def __init__(self, db: Session, root: Path, user_id: int | None, *, revisions: bool = False):
        self.db = db
        self.root = root
        self.user_id = user_id
        self.revisions = revisions

    def _liked(self) -> SQLColumnExpression[bool]:
        if self.user_id is None:
            return false()
        return select(UserLike.meme_id).where(
            UserLike.user_id == self.user_id, UserLike.meme_id == Item.id,
        ).correlate(Item).scalar_subquery().is_not(None)

    def _read(self, item_id: int, *, with_like: bool) -> tuple[Item, bool]:
        if item_id > MAX_ID:
            raise MissingMeme
        stmt = select(Item, self._liked() if with_like else false()).where(
            Item.id == item_id, Item.deleted_at.is_(None),
        ).options(joinedload(Item.collection), joinedload(Item.labels))
        row = self.db.execute(stmt).unique().one_or_none()
        if row is None:
            raise MissingMeme
        return require_media(row[0]), row[1]

    def get(self, item_id: int, *, lock: bool = False) -> Item:
        if not lock:
            return self._read(item_id, with_like=False)[0]
        # 点赞只锁图片本身。
        if item_id > MAX_ID:
            raise MissingMeme
        item = self.db.get(Item, item_id, options=(raiseload("*"),), with_for_update=True)
        return require_media(item if item and item.deleted_at is None else None)

    def detail(self, item_id: int) -> Detail:
        item, liked = self._read(item_id, with_like=True)
        return Detail(data=item.as_meme(revisions=self.revisions), liked_ids=[item_id] if liked else [])

    def page(self, matches: Select[tuple[Item]], query: PageQuery, scope: str,
             *rank: SQLColumnExpression, oldest: bool = False, favorites: bool = False) -> MemePage:
        key = cursor_key(query, scope)
        keys = (*rank, -Item.id) if oldest and rank else (*rank, Item.id)
        if not query.cursor and isinstance(query, SearchQuery) and (query.q or query.ask):
            # 搜索首页随匹配结果计数，避免为了总数再做一次文字匹配和评分。
            count: SQLColumnExpression[int] = func.count().over()
        else:
            # 普通浏览独立计数，让分页查询按索引取够图片就停。
            count = select(func.count()).select_from(matches.subquery()).scalar_subquery()
        stmt = matches
        if query.cursor:
            # v1 游标只保存编号，排序值和匹配条件以本次请求的快照为准。
            item_id = cursor_id(key, query.cursor)
            # 后续页可能已经没有图片，随游标行一起取筛选后的完整总数。
            anchor = self.db.execute(matches.with_only_columns(count, *keys).where(Item.id == item_id)).one_or_none()
            if anchor is None:
                raise InvalidCursor
            total = anchor[0]
            stmt = stmt.where(Item.id > item_id if oldest and not rank else tuple_(*keys) < tuple_(*anchor[1:]))

        order = [Item.id.asc()] if oldest and not rank else [column.desc() for column in keys]
        revision_fields = (Item.media_owner_id, Item.media_version, Item.sha256) if self.revisions else ()
        stmt = stmt.order_by(*order).limit(query.limit + 1).options(
            joinedload(Item.collection), raiseload(Item.labels),
            load_only(Item.id, Item.name, Item.likes, Item.width, Item.height, Item.created_at, Item.series_id,
                      Item.extension, Item.frame_count, Item.duration_ms, *revision_fields, raiseload=True),
        )
        liked = literal(True) if favorites else self._liked()
        counts = () if query.cursor else (count,)
        rows = self.db.execute(stmt.with_only_columns(Item, liked, ordered_tags(self.db), *counts)).all()
        if not query.cursor:
            total = rows[0][3] if rows else 0
        more = len(rows) > query.limit
        batch = rows[:query.limit]
        return MemePage(
            data=[row[0].as_meme(row[2] or [], revisions=self.revisions) for row in batch],
            liked_ids=[row[0].id for row in batch if row[1]], total=total,
            next_cursor=token(key, batch[-1][0].id) if more else None,
        )

    def with_hashes(self, hashes: list[str]) -> list[int]:
        """IDs of the pictures on display with these files, in the same order."""
        if not hashes:
            return []
        rows = self.db.execute(select(Item.sha256, Item.id).where(
            Item.sha256.in_(hashes), Item.visible("static")
        ))
        ids = {sha256: item_id for sha256, item_id in rows}
        return [ids[value] for value in hashes if value in ids]

    def search(self, query: SearchQuery, found: list[str] | None = None) -> MemePage:
        """Only legacy requests give all model hits unconditional priority."""
        if query.advanced:
            return self.search_core(query, found or [])[0]
        stmt = search_engine.filtered(query)
        # Without any other condition, everything would follow. Look for the words themselves instead.
        words = query.q or (None if query.tag or query.series else query.ask)
        if words:
            if words.isascii() and words.isdecimal():
                number = int(words)
                stmt = stmt.where(self.number_matches(number))
            else:
                # 交给同一数据库处理两边的大小写，避免 Python 和数据库按不同规则转换。
                def matches(name):
                    return name.icontains(words, autoescape=True)
                stmt = stmt.where(or_(matches(Item.name), Item.collection.has(matches(Series.name)),
                                      Item.labels.any(MemeTag.label.has(matches(Tag.name)))))
        first = list(dict.fromkeys(self.with_hashes(found or [])))
        if first:
            # 同一张图片只返回一次。模型命中排在前面，其余结果沿用原排序。
            priority = case({item_id: len(first) - i for i, item_id in enumerate(first)}, value=Item.id, else_=0)
            # The original ask prefix ignores tag/series. Opting into an extended filter
            # makes all filters strict even for a client that has not set mode yet.
            if (query.media_type or query.exclude_tag or query.tag_mode == "any" or query.min_likes is not None
                    or query.max_likes is not None or query.added_after or query.added_before):
                base = search_engine.filtered(query)
            else:
                base = select(Item)
            stmt = base.where(or_(Item.id.in_(first), Item.id.in_(stmt.with_only_columns(Item.id))))
            # 模型结果变化或超时时，旧游标不再有效。
            scope = f"memes/{json.dumps(first)}"
            if query.sort == "oldest":
                return self.page(stmt, query, scope, priority, oldest=True)
            if query.sort == "likes":
                return self.page(stmt, query, scope, priority, Item.likes)
            return self.page(stmt, query, scope, priority)
        if query.sort == "likes":
            return self.page(stmt, query, "memes", Item.likes)
        return self.page(stmt, query, "memes", oldest=query.sort == "oldest")

    def number_matches(self, number: int):
        if not 0 < number <= MAX_ID:
            return false()
        target = select(Item.merged_into_id).where(Item.id == number).correlate(None).scalar_subquery()
        return Item.id == func.coalesce(target, number)

    def search_core(self, query: SearchQuery, found: list[str]) -> tuple[MemePage, search_engine.Ranking | None, list[int]]:
        stmt = search_engine.filtered(query)
        words = search_engine.parse(query.q or query.ask)
        if words.number is not None:
            stmt = stmt.where(self.number_matches(words.number))
        elif (query.q or query.ask) and not words.terms:
            stmt = stmt.where(false())  # 标点不能变成无条件浏览
        model_ids = self.with_hashes(found) if words.number is None and query.mode != "text" else []
        scope = "search/v1/" + json.dumps(model_ids)
        ranking = search_engine.ranked(self.db, stmt, words, model_ids, query.media_type) if words.terms else None
        if ranking:
            stmt = ranking.stmt
            if ranking.match.strategy != "direct":
                scope += json.dumps([ranking.match.strategy, ranking.match.terms])
        keys: tuple[SQLColumnExpression, ...] = ()
        if query.sort == "relevance" and ranking:
            keys = ranking.keys
        elif query.sort == "likes":
            keys = (Item.likes,)
        page = self.page(stmt, query, scope, *keys, oldest=query.sort == "oldest")
        return page, ranking, model_ids

    def related(self, item_id: int, query: PageQuery) -> MemePage:
        item = self.get(item_id)
        ranked = self.db.scalars(
            select(SimilarMeme.similar_id).join(Item, Item.id == SimilarMeme.similar_id)
            .where(SimilarMeme.meme_id == item_id, Item.visible("static"), Item.id != item_id)
            .order_by(SimilarMeme.position)
        ).all() if item.extension != "gif" else []
        if ranked:
            # 离线排名最多 24 张。重算或下架改变顺序后，旧游标不能再用。
            priority = case({i: -pos for pos, i in enumerate(ranked)}, value=Item.id)
            matches = select(Item).where(Item.id.in_(ranked), Item.visible("static"))
            return self.page(matches, query, f"related/{item_id}/{json.dumps(ranked)}", priority)

        same = and_(Item.series_id.is_not(None), Item.series_id == item.series_id)
        common = select(func.count()).select_from(MemeTag).where(
            MemeTag.meme_id == Item.id, MemeTag.tag_id.in_([link.tag_id for link in item.labels])
        ).scalar_subquery()
        stmt = select(Item).where(
            Item.visible(), Item.id != item_id, or_(same, common > 0)
        )
        return self.page(stmt, query, f"related/{item_id}", same, common, Item.likes)

    def facets(self, *, series: bool) -> Facets:
        name = Series.name if series else Tag.name
        stmt = select(name, func.count()).select_from(Item).where(Item.visible())
        stmt = stmt.join(Item.collection) if series else stmt.join(Item.labels).join(MemeTag.label)
        # Python codepoint order is independent of the PostgreSQL database locale.
        counts = sorted(self.db.execute(stmt.group_by(name)), key=lambda pair: (-pair[1], pair[0]))
        return Facets(data=[Facet(name=label, count=count) for label, count in counts])

    @staticmethod
    def _cover_candidates(*, series: bool) -> Select[tuple[bool, str, int, int, int, str]]:
        name = Series.name if series else Tag.name
        stmt = select(
            name, Item.id, Item.extension,
            func.count().over(partition_by=name).label("total"),
            func.row_number().over(partition_by=name, order_by=(Item.likes.desc(), Item.id.desc())).label("position"),
        ).select_from(Item).where(Item.visible())
        stmt = stmt.join(Item.collection) if series else stmt.join(Item.labels).join(MemeTag.label)
        ranked = stmt.subquery().c
        # 分类页最多展示 40 个话题，前面的话题最多占用 39 张候选图。
        candidate_limit = 3 if series else MOST_TOPICS
        return select(literal(series), ranked.name, ranked.total, ranked.id, ranked.position, ranked.extension).where(
            ranked.position <= candidate_limit
        )

    def _cover_rows(self):
        rows = self._cover_candidates(series=False).union_all(self._cover_candidates(series=True))
        if not self.revisions:
            for row in self.db.execute(rows.order_by("position")):
                yield (*row, None)
            return

        # Join after ranking so the window functions need not sort every file digest.
        ranked = rows.subquery()
        query = select(ranked, Item).join(Item, Item.id == ranked.c.id).order_by(ranked.c.position).options(
            load_only(Item.id, Item.extension, Item.media_owner_id, Item.media_version, Item.sha256, raiseload=True),
            raiseload("*"),
        )
        yield from self.db.execute(query)

    def categories(self) -> Categories:
        candidates: dict[tuple[bool, str, int], list[int]] = {}
        gif_ids: set[int] = set()
        revisions: dict[int, str] = {}
        for series, label, count, item_id, _, ext, item in self._cover_rows():
            if item is not None and item_id not in revisions:
                revisions[item_id] = item.media_revision
            if ext == "gif":
                gif_ids.add(item_id)
            candidates.setdefault((series, label, count), []).append(item_id)

        used: set[int] = set()
        result = Categories(tags=[], series=[])
        for series, label, count in sorted(candidates, key=lambda key: (-key[2], key[1])):
            covers = candidates[series, label, count]
            if not series:
                cover = next((item_id for item_id in covers if item_id not in used), covers[0])
                used.add(cover)
                covers = [cover]
            group = result.series if series else result.tags
            group.append(Category(name=label, count=count, covers=covers,
                                  cover_revisions={i: revisions[i] for i in covers} if self.revisions else {},
                                  gif_ids=[i for i in covers if i in gif_ids]))
        return result

    def suggestions(self, typed: str, likely: list[tuple[str, list[str]]]) -> Suggestions:
        """Model completions must point to a visible item in this archive."""
        here = set(self.db.scalars(select(Item.sha256).where(
            Item.sha256.in_({value for _, values in likely for value in values}), Item.visible("static")
        ))) if likely else set()
        words = [text.strip() for text, values in likely if not here.isdisjoint(values)]
        return Suggestions(data=search_engine.suggestions(self.db, typed, words, SUGGESTED))

    def favorites(self, query: PageQuery) -> MemePage:
        stmt = select(Item).join(UserLike).where(
            UserLike.user_id == self.user_id, Item.visible()
        )
        return self.page(stmt, query, f"me/likes/{self.user_id}", UserLike.created_at, favorites=True)

    def set_like(self, item_id: int, liked: bool) -> LikeResult:
        item = self.get(item_id, lock=True)
        link = self.db.get(UserLike, (self.user_id, item_id))
        if liked and link is None:
            self.db.add(UserLike(user_id=self.user_id, meme_id=item_id, created_at=datetime.now(timezone.utc)))
            item.likes += 1
        elif not liked and link is not None:
            # A real unlike cancels the original vote(s) across all active Undo layers.
            layers = select(MemeMerge.id).where(MemeMerge.target_id == item_id, MemeMerge.undone_at.is_(None))
            self.db.execute(delete(MergeLike).where(MergeLike.user_id == self.user_id, MergeLike.merge_id.in_(layers)))
            self.db.delete(link)
            item.likes -= 1
        return LikeResult(data=LikeState(id=item_id, likes=item.likes, liked=liked))

    def media(self, item_id: int, revision: str | None = None) -> Item:
        if item_id > MAX_ID:
            raise MissingMeme
        return require_media(media_rows(self.db, [item_id]).get(item_id), revision)

    def image(self, item_id: int, size: Size, revision: str | None = None) -> tuple[Path, str]:
        row = self.media(item_id, revision)
        path = self.root / row.media_key(size)
        if not path.is_file() or not path.resolve().is_relative_to(self.root):
            raise MissingMeme
        if row.extension == "gif" and size != "original" and not check_cover_file(path, row.width, row.height, int(size)):
            raise MissingMeme
        return path, row.media_file(size).extension
