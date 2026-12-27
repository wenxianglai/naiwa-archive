"""Opt-in search. Keep the public v1 literal/ask behaviour in Archive.search."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import re
from unicodedata import normalize

from sqlalchemy import String, case, column, func, literal, literal_column, or_, select, union_all, values
from sqlalchemy.orm import Session

from app.models import ArchiveItem as Item, MemeTag, Series, Tag
from app.schemas.archive import SearchQuery

# A fixed UTC+8 calendar makes today's collection independent of the server's timezone.
BEIJING = timezone(timedelta(hours=8))
NUMBER = re.compile(r"(?:(?:奶蛙|编号)\s*)?(?:nw[\s-]*|#\s*|第\s*)?([0-9]+)\s*号?")
SEPARATORS = re.compile(r"[\s,、。;:!?]+")
SPACED_NUMBER = re.compile(r"(?<!\S)(?:nw[\s-]*|#\s*|第\s*)([0-9]+)\s*号?(?=\s|$)")
GENERIC = re.compile("奶蛙|表情包|图片|梗图")


@dataclass(frozen=True)
class Words:
    number: int | None
    terms: tuple[str, ...]

    def fallback(self) -> tuple[str, ...]:
        # Only after a miss. Never turn a query such as “奶蛙” into unfiltered browsing.
        return tuple(dict.fromkeys(part for term in self.terms for part in GENERIC.split(term) if part))


def parse(text: str | None) -> Words:
    if not text:
        return Words(None, ())
    normalized = normalize("NFKC", text).strip().lower()
    if match := NUMBER.fullmatch(normalized):
        return Words(int(match[1]), ())
    separated = SEPARATORS.sub(" ", normalized)
    separated = SPACED_NUMBER.sub(r"\1", separated)
    terms = tuple(dict.fromkeys(separated.split()))
    # “经典 2” constrains both metadata and ID. Keep multiple numbers as literal text.
    numbered = [(term, match[1]) for term in terms if (match := NUMBER.fullmatch(term))]
    if len(numbered) == 1:
        token, digits = numbered[0]
        return Words(int(digits), tuple(term for term in terms if term != token))
    return Words(None, terms or (normalized,))


def model_input(query: SearchQuery) -> str | None:
    if not query.advanced:
        return query.ask
    if query.mode == "text" or parse(query.q or query.ask).number is not None:
        return None
    if query.mode == "hybrid":
        return query.ask or query.q
    return query.ask


def midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, BEIJING).astimezone(timezone.utc)


def filtered(query: SearchQuery):
    """Exact filters apply to both retrieval paths in advanced search."""
    stmt = select(Item).where(Item.visible())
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


def text_scores(db: Session, terms: tuple[str, ...]):
    """One best field per (picture, word), then require all distinct words."""
    def normalized(field):
        if db.get_bind().dialect.name == "postgresql":
            return func.lower(func.normalize(field, literal_column("NFKC")))
        return func.lower(func.nfkc(field))

    # Keep each field separate: two words may match different tags, but a single
    # word must never straddle adjacent tags. Never interpolate user text into SQL.
    fields = union_all(
        select(Item.id.label("id"), normalized(Item.name).label("text"), literal(100).label("exact"))
        .where(Item.name.is_not(None)),
        select(MemeTag.meme_id, normalized(Tag.name), literal(95)).join(Tag, Tag.id == MemeTag.tag_id),
        select(Item.id, normalized(Series.name), literal(90)).join(Series, Series.id == Item.series_id),
    ).cte("fields").prefix_with("MATERIALIZED", dialect="postgresql")
    words = values(column("term", String)).data([(term,) for term in terms]).cte("words")
    position = func.strpos(fields.c.text, words.c.term)
    points = case(
        (fields.c.text == words.c.term, fields.c.exact),
        ((fields.c.exact == 100) & (position == 1), 85),
        else_=fields.c.exact - 20,
    )
    best = (select(fields.c.id, words.c.term, func.max(points).label("points"))
            .join(words, position > 0).group_by(fields.c.id, words.c.term).subquery())
    return (select(best.c.id, func.sum(best.c.points).label("points"))
            .group_by(best.c.id).having(func.count() == len(terms)).subquery())


def ranked(db: Session, stmt, words: Words, model_ids: list[int]):
    """Merge by ID, never let model hits bypass the already filtered statement."""
    terms = words.terms
    scores = text_scores(db, terms)
    shorter = words.fallback()
    if shorter and shorter != terms:
        exact = stmt.join(scores, scores.c.id == Item.id).with_only_columns(Item.id).limit(1)
        if db.scalar(exact) is None:
            terms = shorter
            scores = text_scores(db, terms)
    if model_ids:
        stmt = stmt.outerjoin(scores, scores.c.id == Item.id).where(
            or_(scores.c.id.is_not(None), Item.id.in_(model_ids)))
    else:
        stmt = stmt.join(scores, scores.c.id == Item.id)

    # Integer units: text scores 70..100, model-only 60. Popularity adds at most
    # five points. Model rank breaks ties without overpowering an exact match.
    count = len(terms)
    popularity = case((Item.likes >= 1000, 5), (Item.likes >= 100, 4), (Item.likes >= 25, 3),
                      (Item.likes >= 5, 2), (Item.likes > 0, 1), else_=0)
    # Model-only matches stay in model order, including when their likes differ.
    relevance = func.coalesce(scores.c.points + popularity * count, 60 * count) * 101
    if model_ids:
        priority = case({key: 100 - i for i, key in enumerate(model_ids)}, value=Item.id, else_=0)
        relevance = relevance + priority * count
    return stmt, relevance
