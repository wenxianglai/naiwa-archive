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
        return tuple(dict.fromkeys(part for term in self.terms for part in GENERIC.split(term) if part))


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


def text_scores(db: Session, terms: tuple[str, ...], phrase: str):
    """Each distinct term must match, possibly in different fields of the same picture."""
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
    match = case(
        ((fields.c.exact == 100) & (fields.c.text == func.lower(phrase)), 3),
        ((fields.c.exact == 100) & (fields.c.key == whole), 2),
        (func.strpos(fields.c.key, whole) > 0, 1),
        else_=0,
    )
    best = (select(fields.c.id, words.c.term, func.max(points).label("points"), func.max(match).label("quality"))
            .join(words, position > 0).group_by(fields.c.id, words.c.term).subquery())
    scores = (select(best.c.id, func.sum(best.c.points).label("points"), func.max(best.c.quality).label("quality"))
              .group_by(best.c.id).having(func.count() == count).subquery())
    return scores, count


def ranked(db: Session, stmt, words: Words, model_ids: list[int]):
    """Merge by ID, never let model hits bypass the already filtered statement."""
    terms = words.terms
    scores, count = text_scores(db, terms, words.phrase)
    shorter = words.fallback()
    if shorter and shorter != terms:
        exact = stmt.join(scores, scores.c.id == Item.id).with_only_columns(Item.id).limit(1)
        if db.scalar(exact) is None:
            scores, count = text_scores(db, shorter, " ".join(shorter))
    if model_ids:
        stmt = stmt.outerjoin(scores, scores.c.id == Item.id).where(
            or_(scores.c.id.is_not(None), Item.id.in_(model_ids)))
    else:
        stmt = stmt.join(scores, scores.c.id == Item.id)

    popularity = case((Item.likes >= 1000, 5), (Item.likes >= 100, 4), (Item.likes >= 25, 3),
                      (Item.likes >= 5, 2), (Item.likes > 0, 1), else_=0)
    relevance = func.coalesce(scores.c.points + popularity * count, 60 * count)
    rank = (func.coalesce(scores.c.quality, 0), relevance)
    if not model_ids:
        return stmt, rank
    priority = case({key: len(model_ids) - i for i, key in enumerate(model_ids)}, value=Item.id, else_=0)
    return stmt, (*rank, priority)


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
               .where(Item.visible(), func.strpos(fields.c.key, query) > 0).distinct().subquery())
    stats = (select(matches.c.value, func.count(), func.max(matches.c.likes))
             .group_by(matches.c.value))

    # Prefix before substring, preserving model order within each tier. For local candidates
    # break ties by gallery coverage, highest likes, then spelling (independent of DB collation).
    model_rank: dict[str, int] = {}
    display: dict[str, str] = {}
    for index, word in enumerate(model_words):
        if can_suggest(word):
            key = suggestion_key(word)
            model_rank.setdefault(key, index)
            display.setdefault(key, word)

    popularity: dict[str, tuple[int, int, str]] = {}
    for word, count, likes in db.execute(stats):
        key = suggestion_key(word)
        if not can_suggest(word):
            continue
        score = (-count, -likes, word)
        if key not in popularity or score < popularity[key]:
            popularity[key] = score
            display[key] = word

    def order(key: str):
        return (not key.startswith(needle), model_rank.get(key, len(model_words)),
                popularity.get(key, (0, 0, display[key])))

    display.pop(needle, None)
    return [display[key] for key in sorted(display, key=order)[:limit]]
