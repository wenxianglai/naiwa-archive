"""Local vocabulary merge. One-step undo stays in this Admin process."""
from dataclasses import dataclass
from hashlib import sha256
import json
from threading import Lock
from typing import Literal, TypeVar
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database import begin_request
from app.models import ArchiveItem as Item, MemeTag, Series, Tag
from app.schemas.archive import Label
from app.services.ingest import lock_writes
from app.services.labels import assign_labels, resolve


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["tag", "series"]
    source: Label
    target: Label


class Confirm(Selection):
    revision: str


class Undo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str


@dataclass
class Restore:
    token: str
    change: Selection
    target_id: int
    before: dict[int, list[str]]
    revision: str


def revision(items: list[Item], *context: int | str) -> str:
    rows = [(i.id, i.sha256, i.tag, i.series, i.name, i.deleted_at is not None, i.merged_into_id) for i in items]
    return sha256(json.dumps([context, rows]).encode()).hexdigest()


Category = TypeVar("Category", Tag, Series)


def categories(db: Session, model: type[Category], change: Selection, write: bool) -> dict[str, Category]:
    query = select(model).where(model.name.in_([change.source, change.target])).order_by(model.id)
    return {obj.name: obj for obj in db.scalars(query.with_for_update() if write else query)}


def inspect(db: Session, change: Selection, write: bool = False):
    if change.source == change.target:
        raise HTTPException(422, "请选择不同的目标名称")
    names = categories(db, Tag, change, write) if change.kind == "tag" else categories(db, Series, change, write)
    if len(names) != 2:
        raise HTTPException(409, "名称已改变，请刷新后重试")
    source, target = names[change.source], names[change.target]
    condition = (Item.labels.any(MemeTag.tag_id == source.id) if change.kind == "tag"
                 else Item.series_id == source.id)
    stmt = select(Item).where(condition).order_by(Item.id)
    rows = list(db.scalars(stmt.with_for_update() if write else stmt))
    return source, target, rows


def routes(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/vocabulary/merge")
    mutex = Lock()
    last: Restore | None = None

    @router.post("/preview")
    def preview(change: Selection):
        with Session(engine) as db:
            begin_request(db, write=False)
            source, target, rows = inspect(db, change)
            return {
                "revision": revision(rows, change.kind, source.id, source.name, target.id, target.name),
                "overlap": sum(change.target in row.tag for row in rows) if change.kind == "tag" else 0,
                "items": [dict(id=row.id, name=row.name, deleted=row.deleted_at is not None,
                               merged=row.merged_into_id is not None) for row in rows],
            }

    @router.post("")
    def merge(change: Confirm):
        nonlocal last
        with mutex, Session(engine) as db:
            with db.begin():
                lock_writes(db)
                source, target, rows = inspect(db, change, True)
                if revision(rows, change.kind, source.id, source.name, target.id, target.name) != change.revision:
                    raise HTTPException(409, "预览后图片或名称已变化，请重新预览")
                before = {row.id: row.tag for row in rows}
                for row in rows:
                    labels = [link.label for link in row.labels]
                    if change.kind == "tag":
                        # Preserve the first position of the two labels and any unrelated tags.
                        tags = dict.fromkeys(target if label is source else label for label in labels)
                        assign_labels(row, list(tags), row.collection)
                    else:
                        assign_labels(row, labels, target)
                db.flush()
                db.delete(source)
                undo = Restore(uuid4().hex, change, target.id, before, revision(rows))
            last = undo
            return {"token": undo.token, "count": len(rows)}

    @router.post("/undo")
    def undo_merge(request: Undo):
        nonlocal last
        with mutex, Session(engine) as db:
            if not last or request.token != last.token:
                raise HTTPException(409, "只能撤销本次后台启动后最近一次合并")
            change = last.change
            model = Tag if change.kind == "tag" else Series
            with db.begin():
                lock_writes(db)
                target = (db.get(Tag, last.target_id, with_for_update=True) if change.kind == "tag"
                          else db.get(Series, last.target_id, with_for_update=True))
                if (not target or target.name != change.target or
                        db.scalar(select(model.id).where(model.name == change.source)) is not None):
                    raise HTTPException(409, "名称已变更或重新使用，不能撤销")
                rows = list(db.scalars(select(Item).where(Item.id.in_(last.before.keys()))
                                       .order_by(Item.id).with_for_update()))
                if revision(rows) != last.revision:
                    raise HTTPException(409, "合并后图片已变化，未覆盖新修改")
                if change.kind == "tag":
                    names = {name for values in last.before.values() for name in values}
                    tags = resolve(db, Tag, sorted(names | {change.source}))
                    for row in rows:
                        assign_labels(row, [tags[t] for t in last.before[row.id]], row.collection)
                else:
                    collection = resolve(db, Series, [change.source])[change.source]
                    for row in rows:
                        assign_labels(row, [link.label for link in row.labels], collection)
            last = None
            return {"count": len(rows)}

    return router
