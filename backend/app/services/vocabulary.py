"""Exact segmentation of continuous queries using only the current public vocabulary."""
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ArchiveItem as Item, MemeTag, Series, Tag
from app.schemas.archive import MediaType

HAN = re.compile(r"[\u3400-\u9fff\U00020000-\U000323af]")


def visible_names(db: Session, media_type: MediaType | None = None):
    tags = (select(Tag.name).select_from(Item).join(MemeTag, MemeTag.meme_id == Item.id)
            .join(Tag, Tag.id == MemeTag.tag_id).where(Item.visible(media_type)))
    series = select(Series.name).select_from(Item).join(Series, Series.id == Item.series_id).where(Item.visible(media_type))
    return db.scalars(tags.union(series))


def eligible(term: str) -> bool:
    # Two pieces of at least two characters each. Never split IDs or short fragments.
    return 4 <= len(term) <= 80 and HAN.search(term) is not None


def split(term: str, vocabulary: set[str]) -> tuple[str, ...]:
    """Prefer fewer pieces, then the longest first piece. Never discard an unknown suffix."""
    if not eligible(term):
        return (term,)
    # Best complete path from each offset to the end. Descending lengths break ties
    # without enumerating every possible partition of a repeated character.
    end = len(term)
    paths: dict[int, tuple[str, ...]] = {end: ()}
    for start in range(end - 2, -1, -1):
        for stop in range(end, start + 1, -1):
            if (start == 0 and stop == end) or stop not in paths or term[start:stop] not in vocabulary:
                continue
            if start not in paths or 1 + len(paths[stop]) < len(paths[start]):
                paths[start] = (term[start:stop], *paths[stop])
    pieces = paths.get(0, (term,))
    # A repeated phrase alone would collapse to one shorter term under AND de-duplication.
    return pieces if len(set(pieces)) > 1 else (term,)
