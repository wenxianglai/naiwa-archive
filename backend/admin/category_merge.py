"""合并词表或移动选中的在架图片，后台进程保留最近一次操作供撤销。"""
from dataclasses import dataclass
from hashlib import sha256
import json
from threading import Lock
from typing import Literal, TypeVar
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, PositiveInt
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database import begin_request
from app.models import ArchiveItem as Item, MemeTag, Series, Tag
from app.schemas.archive import Label
from app.services.ingest import lock_writes
from app.services.labels import assign_labels, resolve


class MovePicture(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: PositiveInt
    digest: str
    name: str | None
    tag: list[str]


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["tag", "series"]
    source: Label
    target: Label
    pictures: list[MovePicture] | None = Field(default=None, min_length=1)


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
    retained_source_id: int | None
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
    selected = {p.id: p for p in change.pictures or []}
    if change.pictures is not None:
        if change.kind != "series" or len(selected) != len(change.pictures):
            raise HTTPException(422, "只能移动合集中的图片，编号不可重复")
        condition = condition & Item.visible() & Item.id.in_(selected.keys())
    stmt = select(Item).where(condition).order_by(Item.id)
    rows = list(db.scalars(stmt.with_for_update() if write else stmt))
    if selected and (len(rows) != len(selected) or any(
            (row.sha256, row.name, row.tag) != (selected[row.id].digest, selected[row.id].name, selected[row.id].tag)
            for row in rows)):
        raise HTTPException(409, "选中的图片已变化，请刷新后重试")
    action = "move" if selected else "merge"
    return source, target, rows, revision(rows, action, change.kind, source.id, source.name, target.id, target.name)


def routes(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/vocabulary/merge")
    mutex = Lock()
    last: Restore | None = None

    @router.post("/preview")
    def preview(change: Selection):
        with Session(engine) as db:
            begin_request(db, write=False)
            _, _, rows, version = inspect(db, change)
            return {
                "revision": version,
                "overlap": sum(change.target in row.tag for row in rows) if change.kind == "tag" else 0,
                "items": [dict(id=row.id, name=row.name, deleted=row.deleted_at is not None,
                               merged=row.merged_into_id is not None, media_type=row.media_type) for row in rows],
            }

    @router.post("")
    def merge(change: Confirm):
        nonlocal last
        with mutex, Session(engine) as db:
            with db.begin():
                lock_writes(db)
                source, target, rows, version = inspect(db, change, True)
                if version != change.revision:
                    raise HTTPException(409, "预览后图片或名称已变化，请重新预览")
                before = {row.id: row.tag for row in rows}
                for row in rows:
                    labels = [link.label for link in row.labels]
                    if change.kind == "tag":
                        # 两个标签都存在时保留靠前的位置。
                        tags = dict.fromkeys(target if label is source else label for label in labels)
                        assign_labels(row, list(tags), row.collection)
                    else:
                        assign_labels(row, labels, target)
                db.flush()
                retained = source.id if change.pictures is not None else None
                if retained is None:
                    db.delete(source)
                undo = Restore(uuid4().hex, change, target.id, retained, before, revision(rows))
            last = undo
            return {"token": undo.token, "count": len(rows)}

    @router.post("/undo")
    def undo_merge(request: Undo):
        nonlocal last
        with mutex, Session(engine) as db:
            if not last or request.token != last.token:
                raise HTTPException(409, "只能撤销本次后台启动后最近一次合并或移动")
            change = last.change
            model = Tag if change.kind == "tag" else Series
            with db.begin():
                lock_writes(db)
                target = (db.get(Tag, last.target_id, with_for_update=True) if change.kind == "tag"
                          else db.get(Series, last.target_id, with_for_update=True))
                source_id = db.scalar(select(model.id).where(model.name == change.source).with_for_update())
                if not target or target.name != change.target or source_id != last.retained_source_id:
                    raise HTTPException(409, "名称已变更或重新使用，不能撤销")
                rows = list(db.scalars(select(Item).where(Item.id.in_(last.before.keys()))
                                       .order_by(Item.id).with_for_update()))
                if revision(rows) != last.revision:
                    raise HTTPException(409, "整理后图片已变化，未覆盖新修改")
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
