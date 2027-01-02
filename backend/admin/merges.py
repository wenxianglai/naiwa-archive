"""Preview, commit and undo manual or confirmed duplicate merges on the local admin only."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from admin import merge_state as changes
from admin.manage import prepare_restored, to_iso
from app.database import begin_request
from app.models import ArchiveItem as Item, DuplicateCandidate, MemeMerge, MergeLike
from app.services.explore_features import feature_directory
from app.services.ingest import Metadata, lock_writes

Id = Annotated[int, Field(gt=0, le=2**63-1)]
Choice = Literal["current", "before"]


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Options(Command):
    target_id: Id | None = None
    media_id: Id | None = None
    metadata: Metadata | None = None


class Manual(Options):
    ids: list[Id] = Field(min_length=2, max_length=2)


class Write(Command):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class Commit(Options, Write):
    pass


class ManualCommit(Manual, Write):
    pass


class Undo(Command):
    resolve: dict[Literal["name", "tag", "series", "media"], Choice] = {}


class UndoCommit(Undo, Write):
    pass


def fingerprint(*values) -> str:
    raw = json.dumps(values, sort_keys=True, ensure_ascii=False, default=str)
    return sha256(raw.encode()).hexdigest()


def latest(db: Session, target_id: int) -> int | None:
    return db.scalar(select(func.max(MemeMerge.id)).where(
        MemeMerge.target_id == target_id, MemeMerge.undone_at.is_(None)))


def record(db: Session, merge_id: int) -> MemeMerge:
    row = db.get(MemeMerge, merge_id)
    if row is None:
        raise HTTPException(404, "找不到这条合并记录")
    return row


def summary(row: MemeMerge) -> dict:
    return {"id": row.id, "target_id": row.target_id, "source_id": row.source_id,
            "candidate_id": row.candidate_id, "created_at": to_iso(row.created_at),
            "undone_at": to_iso(row.undone_at) if row.undone_at else None}


def replay(db: Session, change: Write, digest: str, *, undo: bool = False) -> dict | None:
    previous = db.scalar(select(MemeMerge).where(or_(
        MemeMerge.operation_id == change.operation_id, MemeMerge.undo_operation_id == change.operation_id)))
    if previous is None:
        return None
    if digest != (previous.undo_hash if undo else previous.request_hash):
        raise HTTPException(409, "operation_id 已用于不同请求")
    return previous.snapshot["undo_result" if undo else "result"]


def require_revision(change: Write, preview: dict) -> None:
    if change.revision != preview["revision"]:
        raise HTTPException(409, "预览已过期，请重新预览")
    if preview["conflicts"]:
        raise HTTPException(409, "请先处理冲突并重新预览")


def load_pair(db: Session, ids: list[int], *, write: bool) -> dict[int, Item]:
    if len(set(ids)) != 2:
        raise HTTPException(422, "请选择两张不同的图片")
    query = select(Item).where(Item.id.in_(ids)).order_by(Item.id)
    rows = {row.id: row for row in db.scalars(query.with_for_update() if write else query)}
    if len(rows) != 2 or any(row.deleted_at for row in rows.values()):
        raise HTTPException(409, "图片不存在或已下架，请先恢复档案")
    return rows


def merge(root: Path, engine: Engine, change: Options, candidate_id: int | None = None) -> dict:
    inputs = change.model_dump(exclude_unset=True, exclude={"revision", "operation_id"})
    digest = fingerprint("merge", candidate_id, inputs, getattr(change, "revision", None))
    with Session(engine) as db, db.begin():
        if isinstance(change, Write):
            lock_writes(db)
            if previous := replay(db, change, digest):
                return previous
        else:
            begin_request(db, write=False)
        candidate = db.get(DuplicateCandidate, candidate_id) if candidate_id is not None else None
        if isinstance(change, Manual):
            ids = change.ids
        elif candidate and candidate.active and candidate.status == "confirmed":
            ids = [candidate.a_id, candidate.b_id]
        else:
            raise HTTPException(409, "请先确认有效的重复图片对")
        rows = load_pair(db, ids, write=isinstance(change, Write))
        if candidate and (any(row.extension == "gif" for row in rows.values())
                          or rows[candidate.a_id].sha256 != candidate.a_digest
                          or rows[candidate.b_id].sha256 != candidate.b_digest):
            raise HTTPException(409, "候选图片已替换，请重新扫描")
        if any(row.merged_into_id is not None for row in rows.values()):
            raise HTTPException(409, "请选择在架主图，不能合并旧编号")
        if any(i is not None and i not in rows for i in (change.target_id, change.media_id)):
            raise HTTPException(422, "保留编号和图片必须来自所选图片对")
        history = {i: latest(db, i) for i in ids}
        required = [i for i in ids if history[i] is not None]
        if len(required) == 2:
            raise HTTPException(409, "两张主图都有合并记录，请先撤销其中一张的合并")
        target = rows[change.target_id or (required[0] if required else min(ids))]
        source = next(row for row in rows.values() if row != target)
        if history[source.id] is not None:
            raise HTTPException(409, "来源已有合并记录，请保留它的编号或先撤销合并")
        a, b = changes.state(target), changes.state(source)
        changes.verify_media(db, root, ids, a, b)
        va, vb = changes.votes(db, target), changes.votes(db, source)
        combined = changes.combine(va, vb)
        media_id = change.media_id or max((target, source), key=lambda r: r.width * r.height).id
        overrides = change.metadata.model_dump(exclude_unset=True) if change.metadata else {}
        conflicts = []
        if a["series"] and b["series"] and a["series"] != b["series"] and "series" not in overrides:
            conflicts.append("series")
        legacy = a["legacy_likes"] + b["legacy_likes"]
        after = {**a, "name": a["name"] or b["name"], "series": a["series"] or b["series"],
                 "tag": list(dict.fromkeys(a["tag"] + b["tag"])), **overrides,
                 "media": (a if media_id == target.id else b)["media"],
                 "likes": legacy + len(combined), "legacy_likes": legacy}
        hidden = {**b, "likes": 0, "legacy_likes": 0, "media": (b if media_id == target.id else a)["media"]}
        preview = {"target": a, "target_locked": bool(required), "source": b, "after": after, "media_id": media_id,
                   "overlap": len(va) + len(vb) - len(combined), "registered": len(combined),
                   "conflicts": conflicts, "can_merge": not conflicts,
                   "warnings": ["将使用来源图片，保留两份原文件"] if media_id == source.id else []}
        preview["revision"] = fingerprint(candidate_id, candidate.revision if candidate else None,
                                          inputs, preview, va, vb, history[target.id])
        if not isinstance(change, Write):
            return preview
        require_revision(change, preview)
        row = MemeMerge(target_id=target.id, source_id=source.id, candidate_id=candidate_id,
                        operation_id=change.operation_id, request_hash=digest, snapshot=preview)
        db.add(row)
        db.flush()
        changes.remember(db, row.id, va, vb)
        changes.apply_pair(db, target, source, after, hidden, combined, {}, undo=False)
        result = {**summary(row), "after": after, "overlap": preview["overlap"]}
        row.snapshot = {**preview, "result": result}
        return result


def revert_metadata(current: dict, snapshot: dict, change: Undo) -> tuple[dict, list[str]]:
    before, after = snapshot["target"], snapshot["after"]
    proposed = {**before, "media": changes.media_facts(before["media"])}
    after = {**after, "media": changes.media_facts(after["media"])}
    conflicts = []
    for key in ("name", "series", "tag", "media"):
        if current[key] == after[key]:
            continue
        if key in change.resolve:
            if change.resolve[key] == "current":
                proposed[key] = current[key]
        elif key == "tag" and current[key][:len(after[key])] == after[key]:
            proposed[key] = list(dict.fromkeys(before[key] + current[key][len(after[key]):]))
        else:
            conflicts.append(key)
    return proposed, conflicts


def plan_undo(
    db: Session, root: Path, merge_id: int, change: Undo, *, write: bool,
) -> tuple[dict, MemeMerge, Item, Item, changes.Votes, changes.Votes]:
    row = record(db, merge_id)
    if row.undone_at is not None or latest(db, row.target_id) != merge_id:
        raise HTTPException(409, "只能撤销该主图最近一次尚未撤销的合并")
    ids = [row.target_id, row.source_id]
    rows = load_pair(db, ids, write=write)
    target, source = rows[row.target_id], rows[row.source_id]
    if target.merged_into_id or source.merged_into_id != target.id or changes.votes(db, source):
        raise HTTPException(409, "档案关系已经改变")
    current, hidden = changes.state(target), changes.state(source)
    a, conflicts = revert_metadata(current, row.snapshot, change)
    # Hidden labels stay linked to vocabulary renames.
    b = {**row.snapshot["source"], "tag": hidden["tag"], "series": hidden["series"]}
    b["media"] = changes.media_facts(b["media"])
    votes = changes.votes(db, target)
    va, vb = changes.split(db, merge_id, votes)
    a["likes"], b["likes"] = a["legacy_likes"] + len(va), b["legacy_likes"] + len(vb)
    changes.verify_media(db, root, ids, a, b)
    preview = {"current": current, "target": a, "source": b, "conflicts": conflicts,
               "can_undo": not conflicts}
    preview["revision"] = fingerprint(merge_id, change.resolve, preview, hidden, va, vb)
    return preview, row, target, source, va, vb


def undo(root: Path, engine: Engine, merge_id: int, change: Undo) -> dict:
    digest = fingerprint("undo", merge_id, change.model_dump())
    if isinstance(change, Write) and (directory := feature_directory()):
        # 先按冲突选择解析两份最终原图。关闭只读事务后推理，再在写锁下复核整个预览。
        with Session(engine) as db:
            begin_request(db, write=False)
            if previous := replay(db, change, digest, undo=True):
                return previous
            preview, *_ = plan_undo(db, root, merge_id, change, write=False)
            require_revision(change, preview)
        originals = (changes.media_item(preview[key]["media"]) for key in ("target", "source"))
        prepare_restored(root, directory, originals)
    with Session(engine) as db, db.begin():
        if isinstance(change, Write):
            lock_writes(db)
            if previous := replay(db, change, digest, undo=True):
                return previous
        else:
            begin_request(db, write=False)
        preview, row, target, source, va, vb = plan_undo(db, root, merge_id, change, write=isinstance(change, Write))
        if not isinstance(change, Write):
            return preview
        require_revision(change, preview)
        a, b = preview["target"], preview["source"]
        changes.apply_pair(db, target, source, a, b, va, vb, undo=True)
        db.execute(delete(MergeLike).where(MergeLike.merge_id == merge_id))
        row.undo_operation_id, row.undo_hash = change.operation_id, digest
        row.undone_at = datetime.now(timezone.utc)
        result = {**summary(row), "target": a, "source": b}
        row.snapshot = {**row.snapshot, "undo_result": result}
        return result


def routes(root: Path, engine: Engine) -> APIRouter:
    router = APIRouter()

    @router.post("/merges/preview")
    def preview(change: Manual):
        return merge(root, engine, change)

    @router.post("/merges")
    def execute(change: ManualCommit):
        return merge(root, engine, change)

    @router.post("/duplicates/{candidate_id}/merge/preview")
    def preview_candidate(candidate_id: Id, change: Options):
        return merge(root, engine, change, candidate_id)

    @router.post("/duplicates/{candidate_id}/merge")
    def execute_candidate(candidate_id: Id, change: Commit):
        return merge(root, engine, change, candidate_id)

    @router.post("/merges/{merge_id}/undo/preview")
    def preview_undo(merge_id: Id, change: Undo):
        return undo(root, engine, merge_id, change)

    @router.post("/merges/{merge_id}/undo")
    def execute_undo(merge_id: Id, change: UndoCommit):
        return undo(root, engine, merge_id, change)

    @router.get("/merges/{merge_id}")
    def detail(merge_id: Id):
        with Session(engine) as db:
            row = record(db, merge_id)
            return {**summary(row), **row.snapshot}

    @router.get("/merges")
    @router.get("/library/{item_id}/merges")
    def history(item_id: Id | None = None, limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0)):
        with Session(engine) as db:
            begin_request(db, write=False)
            query = select(MemeMerge)
            if item_id is not None:
                query = query.where(or_(MemeMerge.target_id == item_id, MemeMerge.source_id == item_id))
            page = query.order_by(MemeMerge.id.desc()).limit(limit).offset(offset)
            return {"total": db.scalar(select(func.count()).select_from(query.subquery())),
                    "items": [summary(row) for row in db.scalars(page)]}

    return router
