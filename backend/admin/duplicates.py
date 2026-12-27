"""Private duplicate review queue. A decision never hides, replaces or merges an image."""
from concurrent.futures import CancelledError
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, aliased

from admin.manage import describe, to_iso
from app.database import begin_request
from app.models import ArchiveItem as Item, DuplicateCandidate as Pair
from app.services.duplicates import (
    Adapter, Report, check_cancel, configured_adapter, report_directory, scan_report, snapshot_ids,
)
from app.services.ingest import lock_writes


def publish(engine: Engine, report: Report) -> None:
    """Reconcile under the same lock as import/replace, after inference has finished."""
    with Session(engine) as db, db.begin():
        lock_writes(db)
        images = [(i, digest) for i, digest in db.execute(
            select(Item.id, Item.sha256).where(Item.deleted_at.is_(None)).order_by(Item.id))]
        if snapshot_ids(images) != report.snapshot:
            raise ValueError("在架图片已经变化，未更新复核列表，请重新扫描")
        digests = dict(images)
        existing = {(p.a_id, p.b_id, p.a_digest, p.b_digest): p for p in db.scalars(select(Pair))}
        now = datetime.now(timezone.utc)
        for match in report.result.pairs:
            a, b = match.a, match.b
            row = existing.pop((a, b, digests[a], digests[b]), None)
            if row is None:
                row = Pair(a_id=a, b_id=b, a_digest=digests[a], b_digest=digests[b], status="pending")
                db.add(row)
            row.score = match.score
            row.model_version = report.result.model_version
            row.detected_at = now
            row.active = True
            row.revision = uuid4().hex
        for old in existing.values():
            if old.active:
                old.active = False
                old.revision = uuid4().hex


class Job(BaseModel):
    id: str | None = None
    state: Literal["idle", "running", "stopping", "stopped", "publishing", "done", "failed"] = "idle"
    processed: int | None = None
    pairs: int | None = None
    cached: bool | None = None
    error: str | None = None


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Scan(Command):
    mode: Literal["auto", "full", "report"] = "auto"


class Stop(Command):
    id: str


class Decision(Command):
    revision: str = Field(pattern=r"^[a-f0-9]{32}$")


class Jobs:
    def __init__(self, root: Path, engine: Engine):
        self.root = root
        self.engine = engine
        self.lock = Lock()
        self.job = Job()
        self.cancel = Event()
        self.thread: Thread | None = None

    def status(self) -> Job:
        with self.lock:
            return self.job.model_copy()

    def start(self, request: Scan) -> Job:
        with self.lock:
            if self.job.state in ("running", "stopping", "publishing"):
                raise HTTPException(409, "已有查重任务正在运行")
            try:
                adapter = configured_adapter(False)
            except (OSError, ValueError) as exc:
                raise HTTPException(503, "请先配置专用查重模型并运行 bun run duplicates:check") from exc
            self.cancel = Event()
            self.job = Job(id=uuid4().hex, state="running")
            self.thread = Thread(target=self._run, args=(adapter, request.mode), daemon=True)
            try:
                self.thread.start()
            except RuntimeError as exc:
                self.thread = None
                self.job.state = "failed"
                self.job.error = "无法启动查重线程"
                raise HTTPException(503, self.job.error) from exc
            return self.job.model_copy()

    def stop(self, request: Stop) -> Job:
        with self.lock:
            if self.job.id != request.id or self.job.state not in ("running", "stopping"):
                raise HTTPException(409, "任务已变化或已开始写入，请刷新")
            self.cancel.set()
            self.job.state = "stopping"
            return self.job.model_copy()

    def close(self) -> None:
        self.cancel.set()
        if self.thread:
            self.thread.join()

    def _run(self, adapter: Adapter, mode: str) -> None:
        try:
            report, cached = scan_report(
                self.engine, self.root, report_directory(self.engine, self.root), adapter,
                full=mode == "full", report_only=mode == "report", stop=self.cancel)
            with self.lock:
                check_cancel(self.cancel)
                self.job.state = "publishing"
                self.job.processed = len(report.result.processed)
                self.job.pairs = len(report.result.pairs)
                self.job.cached = cached
            publish(self.engine, report)
        except CancelledError:
            with self.lock:
                self.job.state = "stopped"
        except Exception as exc:
            with self.lock:
                if self.cancel.is_set() and self.job.state == "stopping":
                    self.job.state = "stopped"
                else:
                    self.job.state = "failed"
                    self.job.error = str(exc) if isinstance(exc, ValueError) else "查重未完成，请检查模型、原图和数据库"
        else:
            with self.lock:
                self.job.state = "done"


def visible():
    left, right = aliased(Item), aliased(Item)
    return (select(Pair, left, right)
            .join(left, left.id == Pair.a_id).join(right, right.id == Pair.b_id)
            .where(Pair.active, left.deleted_at.is_(None), right.deleted_at.is_(None),
                   left.sha256 == Pair.a_digest, right.sha256 == Pair.b_digest))


def entry(row: Pair, a: Item, b: Item) -> dict:
    return {"id": row.id, "revision": row.revision, "status": row.status, "score": row.score,
            "model_version": row.model_version, "detected_at": to_iso(row.detected_at),
            "reviewed_at": to_iso(row.reviewed_at) if row.reviewed_at else None,
            "a": describe(a), "b": describe(b)}


def routes(jobs: Jobs) -> APIRouter:
    router = APIRouter(prefix="/duplicates")
    router.get("/scan")(jobs.status)
    router.post("/scan", status_code=202)(jobs.start)
    router.post("/scan/stop")(jobs.stop)

    @router.get("")
    def listing(status: Literal["all", "pending", "deferred", "confirmed", "dismissed"] = "pending",
                limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0)):
        with Session(jobs.engine) as db:
            begin_request(db, write=False)
            query = visible()
            if status != "all":
                query = query.where(Pair.status == status)
            total = db.scalar(select(func.count()).select_from(query.subquery()))
            page = query.order_by(Pair.score.desc(), Pair.id).offset(offset).limit(limit)
            return {"total": total, "items": [entry(*row) for row in db.execute(page)]}

    @router.get("/{pair_id}")
    def detail(pair_id: int):
        with Session(jobs.engine) as db:
            begin_request(db, write=False)
            row = db.execute(visible().where(Pair.id == pair_id)).one_or_none()
            if row is None:
                raise HTTPException(404, "图片对不存在或已过期")
            return entry(*row)

    @router.post("/{pair_id}/{action}")
    def decide(pair_id: int, action: Literal["dismiss", "defer", "confirm", "reopen"], change: Decision):
        with Session(jobs.engine) as db, db.begin():
            lock_writes(db)
            current = db.execute(visible().where(Pair.id == pair_id)).one_or_none()
            if current is None or current[0].revision != change.revision:
                raise HTTPException(409, "图片或复核状态已变化，请刷新后重试")
            row, a, b = current
            row.status = {"dismiss": "dismissed", "defer": "deferred",
                          "confirm": "confirmed", "reopen": "pending"}[action]
            row.reviewed_at = None if action == "reopen" else datetime.now(timezone.utc)
            row.revision = uuid4().hex
            return entry(row, a, b)

    return router
