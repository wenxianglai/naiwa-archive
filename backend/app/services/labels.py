"""Resolve the shared vocabulary in the same transaction as the image."""
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import ArchiveItem, MemeTag, Series, Tag


def resolve(db: Session, model, names: list[str]):
    if not names:
        return {}
    stmt = select(model).where(model.name.in_(names))
    existing = {row.name: row for row in db.scalars(stmt)}
    missing = sorted(set(names) - existing.keys())
    if missing:
        if db.get_bind().dialect.name == "postgresql":
            # Two editors can create the same label on different images.
            db.execute(insert(model).values([{"name": name} for name in missing])
                       .on_conflict_do_nothing(index_elements=["name"]))
            return {row.name: row for row in db.scalars(stmt)}
        for name in missing:
            existing[name] = model(name=name)
            db.add(existing[name])
    return existing


def set_labels(db: Session, item: ArchiveItem, tags: list[str], series: str | None):
    labels = resolve(db, Tag, tags)
    collection = resolve(db, Series, [series])[series] if series else None
    assign_labels(item, [labels[name] for name in tags], collection)


def assign_labels(item: ArchiveItem, labels: list[Tag], collection: Series | None):
    item.collection = collection
    previous = {link.label.name: link for link in item.labels}
    links = []
    for index, label in enumerate(labels):
        link = previous.get(label.name) or MemeTag(label=label)
        link.position = index
        links.append(link)
    item.labels = links
    if item.id is not None:
        item.updated_at = datetime.now(timezone.utc)
