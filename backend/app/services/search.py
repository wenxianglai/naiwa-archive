"""Opt-in search. Keep the public v1 literal/ask behaviour in Archive.search."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from itertools import groupby
import re
from unicodedata import normalize

from sqlalchemy import Integer, SQLColumnExpression, Select, String, and_, case, column, func, literal, literal_column, or_, select, union_all, values
from sqlalchemy.orm import Session
from sqlalchemy.sql.selectable import Subquery

from app.models import ArchiveItem as Item, MemeTag, Series, Tag
from app.schemas.archive import SearchQuery
from app.services import vocabulary

# A fixed UTC+8 calendar makes today's collection independent of the server's timezone.
BEIJING = timezone(timedelta(hours=8))
NUMBER = re.compile(
    r"(?<!\S)(?:(?:奶蛙|编号)\s*)?(?:nw[\s-]*|#\s*|第\s*)?([0-9]+)(?:\s*号)?(?!\S)", re.IGNORECASE
)
SEPARATORS = re.compile(r"[\s,、。;:!?]+")
GENERIC = re.compile("奶蛙|表情包|图片|梗图")
INVALID_WORD = re.compile(r"[\x00\ud800-\udfff]")

# NFKC already maps full-width ASCII and ideographic spaces. Keep %, #, math symbols and emoji.
IGNORED = " \t\n\r\v\f\x1c\x1d\x1e\x1f\x85\u1680\u2028\u2029" + (
    """,.、。;:!?'"/\\()[]{}<>「」『』【】〔〕《》〈〉“”‘’…·•_-–—‐‑‒"""
)
REMOVE = str.maketrans("", "", IGNORED)


def compact(text: str) -> str:
    """Remove separators from a single NFKC field. Never concatenate distinct labels."""
    return text.translate(REMOVE)


def suggestion_key(text: str) -> str:
    return compact(normalize("NFKC", text)).casefold()


@dataclass(frozen=True)
class Words:
    number: int | None
    terms: tuple[str, ...]
    phrase: str = ""

    def fallback(self) -> tuple[str, ...]:
        # Only after a miss. Never turn a query such as “奶蛙” into unfiltered browsing.
        return tuple(dict.fromkeys(
            part for term in self.terms for part in GENERIC.split(term) if compact(part) or term == "_"
        ))


def parse(text: str | None) -> Words:
    if not text:
        return Words(None, ())
    normalized = normalize("NFKC", text).strip()
    separated = SEPARATORS.sub(" ", normalized)
    # Recognize IDs before dropping any punctuation. A standalone "_" remains a literal.
    tokens = NUMBER.sub(r"\1", separated).split()
    terms = tuple(dict.fromkeys(part for part in tokens if compact(part) or normalized == "_"))
    # “经典 2” constrains both metadata and ID. Keep multiple numbers as literal text.
    numbered = [term for term in terms if term.isascii() and term.isdecimal()]
    if len(numbered) == 1:
        token = numbered[0]
        rest = tuple(term for term in terms if term != token)
        return Words(int(token), rest, " ".join(rest))
    return Words(None, terms, normalized)


def model_input(query: SearchQuery) -> str | None:
    if query.media_type == "gif":
        return None  # GIFs are never indexed by the image model.
    if not query.advanced:
        return query.ask
    words = parse(query.q or query.ask)
    if query.mode == "text" or words.number is not None or not words.terms:
        return None
    if query.mode == "hybrid":
        return query.ask or query.q
    return query.ask


def midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, BEIJING).astimezone(timezone.utc)


def filtered(query: SearchQuery):
    """Exact filters apply to both retrieval paths in advanced search."""
    stmt = select(Item).where(Item.visible())
    if query.media_type:
        stmt = stmt.where(Item.extension == "gif" if query.media_type == "gif" else Item.extension != "gif")
    if query.series:
        stmt = stmt.where(Item.collection.has(Series.name == query.series))
    if query.tag and query.tag_mode == "any":
        stmt = stmt.where(Item.labels.any(MemeTag.label.has(Tag.name.in_(query.tag))))
    else:
        for label in sorted(set(query.tag)):
            stmt = stmt.where(Item.labels.any(MemeTag.label.has(Tag.name == label)))
    if query.exclude_tag:
        stmt = stmt.where(~Item.labels.any(MemeTag.label.has(Tag.name.in_(query.exclude_tag))))
    if query.min_likes is not None:
        stmt = stmt.where(Item.likes >= query.min_likes)
    if query.max_likes is not None:
        stmt = stmt.where(Item.likes <= query.max_likes)
    if query.added_after and query.added_after > date.min:
        stmt = stmt.where(Item.created_at >= midnight(query.added_after))
    if query.added_before and query.added_before < date.max:
        stmt = stmt.where(Item.created_at < midnight(query.added_before + timedelta(days=1)))
    return stmt


def field_values():
    """Name, each tag and series are independent candidates for both search and completion."""
    return union_all(
        select(Item.id.label("id"), Item.name.label("value"), literal(100).label("exact"))
        .where(Item.name.is_not(None)),
        select(MemeTag.meme_id, Tag.name, literal(95)).join(Tag, Tag.id == MemeTag.tag_id),
        select(Item.id, Series.name, literal(90)).join(Series, Series.id == Item.series_id),
    ).subquery()


def normalized_fields(db: Session):
    source = field_values()
    if db.get_bind().dialect.name == "postgresql":
        text = func.normalize(source.c.value, literal_column("NFKC"))
        stripped = func.translate(text, IGNORED, "")
    else:
        text = func.nfkc(source.c.value)
        stripped = func.compact(text)
    return select(source, func.lower(text).label("text"), func.lower(stripped).label("key"))


@dataclass(frozen=True)
class Match:
    terms: tuple[str, ...]
    phrase: str
    strategy: str


def alternatives(db: Session, words: Words):
    """Lazily load vocabulary only if the preceding text strategies missed."""
    shorter = words.fallback()
    generic = bool(shorter) and shorter != words.terms
    if generic:
        yield Match(shorter, " ".join(shorter), "generic")

    seen = {words.terms, shorter}
    names = None
    for terms in (words.terms, shorter if generic else ()):
        keys = [suggestion_key(term) for term in terms]
        if not any(vocabulary.eligible(key) for key in keys):
            continue
        if names is None:
            names = {suggestion_key(value) for value in vocabulary.visible_names(db)}
        parts: list[str] = []
        for term, key in zip(terms, keys):
            pieces = vocabulary.split(key, names)
            parts.extend(pieces if len(pieces) > 1 else (term,))
        split = tuple(dict.fromkeys(parts))
        if split not in seen:
            seen.add(split)
            strategy = "vocabulary" if terms == words.terms else "generic_vocabulary"
            yield Match(split, " ".join(terms), strategy)


def ordered_gap(field, terms: tuple[str, ...]):
    """Gap between ordered, non-overlapping first occurrences within one field."""
    if len(terms) < 2:
        return literal(None).cast(Integer)
    parts = [func.lower(compact(term) or term) for term in terms]
    positions = [func.strpos(field, part) for part in parts]
    gaps = [positions[i + 1] - positions[i] - func.length(parts[i]) for i in range(len(parts) - 1)]
    ordered = and_(positions[0] > 0, *(gap >= 0 for gap in gaps))
    distance = positions[-1] - positions[0] - func.length(func.lower("".join(compact(t) or t for t in terms[:-1])))
    return case((ordered, distance), else_=None)


def text_scores(db: Session, match: Match):
    """Score each distinct term once. Retain the winning fields for Admin inspection."""
    terms, phrase = match.terms, match.phrase
    fields = normalized_fields(db).cte("fields").prefix_with("MATERIALIZED", dialect="postgresql")
    raw = values(column("term", String)).data([(compact(term) or term,) for term in terms]).cte("raw_words")
    words = select(func.lower(raw.c.term).label("term")).distinct().cte("words")
    count = select(func.count()).select_from(words).scalar_subquery()
    # A standalone underscore is a literal, but underscores inside a phrase are separators.
    field = fields.c.text if phrase == "_" else fields.c.key
    position = func.strpos(field, words.c.term)
    points = case(
        (field == words.c.term, fields.c.exact),
        ((fields.c.exact == 100) & (position == 1), 85),
        else_=fields.c.exact - 20,
    )
    # Keep the full phrase before token de-duplication. Prefer a literal title, then a
    # compact title, then a contiguous match over scattered AND terms.
    whole = func.lower(compact(phrase) or phrase)
    quality = case(
        ((fields.c.exact == 100) & (fields.c.text == func.lower(phrase)), 3),
        ((fields.c.exact == 100) & (fields.c.key == whole), 2),
        (func.strpos(fields.c.key, whole) > 0, 1),
        else_=0,
    )
    hits = (select(fields.c.id, words.c.term, fields.c.value, fields.c.exact,
                   points.label("points"), quality.label("quality"), ordered_gap(field, terms).label("gap"))
            .join(words, position > 0).subquery())
    best = (select(hits.c.id, hits.c.term, func.max(hits.c.points).label("points"),
                   func.max(hits.c.quality).label("quality"), func.min(hits.c.gap).label("gap"))
            .group_by(hits.c.id, hits.c.term).subquery())
    scores = (select(best.c.id, func.sum(best.c.points).label("points"), func.max(best.c.quality).label("quality"),
                     func.min(best.c.gap).label("gap"))
              .group_by(best.c.id).having(func.count() == count).subquery())
    return scores, count, hits


@dataclass(frozen=True)
class Ranking:
    """Public paging and local diagnostics share the same match, SQL and ranking keys."""
    stmt: Select[tuple[Item]]
    keys: tuple[SQLColumnExpression, ...]
    match: Match
    scores: Subquery
    hits: Subquery
    count: SQLColumnExpression
    popularity: SQLColumnExpression
    relevance: SQLColumnExpression


def ranked(db: Session, stmt, words: Words, model_ids: list[int]) -> Ranking:
    """Only consider a broader reading if there is no text match inside the requested filters."""
    match = Match(words.terms, words.phrase, "direct")
    scores, count, hits = text_scores(db, match)
    # Ordinary short queries need no extra SQL. Defer reading the vocabulary until after a miss.
    if words.fallback() != words.terms or any(vocabulary.eligible(compact(term)) for term in words.terms):
        options = alternatives(db, words)
        while db.scalar(stmt.join(scores, scores.c.id == Item.id).with_only_columns(Item.id).limit(1)) is None:
            alternative = next(options, None)
            if alternative is None:
                break
            match = alternative
            scores, count, hits = text_scores(db, match)
    if model_ids:
        stmt = stmt.outerjoin(scores, scores.c.id == Item.id).where(
            or_(scores.c.id.is_not(None), Item.id.in_(model_ids)))
    else:
        stmt = stmt.join(scores, scores.c.id == Item.id)

    popularity = case((Item.likes >= 1000, 5), (Item.likes >= 100, 4), (Item.likes >= 25, 3),
                      (Item.likes >= 5, 2), (Item.likes > 0, 1), else_=0)
    relevance = func.coalesce(scores.c.points + popularity * count, 60 * count)
    # The phrase tier always wins. Within scattered matches, prefer ordered terms
    # in one field and then the smaller gap. Scores and model ties follow as before.
    tier = func.coalesce(scores.c.quality, 0)
    gap = case((tier == 0, scores.c.gap))
    ordered = case((gap.is_not(None), 1), else_=0)
    rank: tuple[SQLColumnExpression, ...] = (tier, ordered, -func.coalesce(gap, 0), relevance)
    if model_ids:
        priority = case({key: len(model_ids) - i for i, key in enumerate(model_ids)}, value=Item.id, else_=0)
        rank = (*rank, priority)
    return Ranking(stmt, rank, match, scores, hits, count, popularity, relevance)


def can_suggest(text: str) -> bool:
    """Only send searchable text to the model. IDs, blank keys and invalid words can't complete."""
    return (1 <= len(text) <= 80 and not INVALID_WORD.search(text) and bool(suggestion_key(text))
            and parse(text).number is None)


def suggestions(db: Session, typed: str, model_words: list[str], limit: int) -> list[str]:
    """Keep original spellings. Each visible picture counts once for any given candidate."""
    needle = suggestion_key(typed)
    fields = normalized_fields(db).subquery()
    query = func.lower(compact(normalize("NFKC", typed)))
    matches = (select(fields.c.value, Item.id, Item.likes).join(Item, Item.id == fields.c.id)
               .where(Item.visible(), func.strpos(fields.c.key, query) > 0).order_by(fields.c.value))

    # Prefix before substring, preserving model order within each tier. For local candidates
    # break ties by gallery coverage, highest likes, then spelling (independent of DB collation).
    model_rank: dict[str, int] = {}
    display: dict[str, str] = {}
    for index, word in enumerate(model_words):
        if can_suggest(word):
            key = suggestion_key(word)
            model_rank.setdefault(key, index)
            display.setdefault(key, word)

    # 按原文选展示词，按归一化后的词合并图片。同一张图的多个字段只计一次。
    pictures: dict[str, dict[int, int]] = {}
    spellings: dict[str, tuple[int, int, str]] = {}
    for word, rows in groupby(db.execute(matches), key=lambda row: row.value):
        if not can_suggest(word):
            continue
        key = suggestion_key(word)
        likes = {row.id: row.likes for row in rows}
        pictures.setdefault(key, {}).update(likes)
        score = (-len(likes), -max(likes.values()), word)
        if key not in spellings or score < spellings[key]:
            spellings[key] = score
            display[key] = word

    def order(key: str):
        likes = pictures.get(key, {})
        return (not key.startswith(needle), model_rank.get(key, len(model_words)),
                -len(likes), -max(likes.values(), default=0), display[key])

    display.pop(needle, None)
    return [display[key] for key in sorted(display, key=order)[:limit]]
