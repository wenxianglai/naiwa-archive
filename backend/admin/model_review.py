"""云端只分发待审原图和保存建议。任务属于一个管理进程，不跨重启恢复租约。"""
from collections.abc import Callable, Container, Iterable
from contextlib import AbstractContextManager, suppress
from dataclasses import dataclass
from pathlib import Path
from stat import S_ISREG
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Annotated, Literal, TYPE_CHECKING
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.schemas.archive import Label
from app.services.ingest import Metadata

if TYPE_CHECKING:
    from admin.inbox import Entry

ONLINE = 30
LEASE = 300
MAX_JOBS = 128
MAX_IMAGE = 32 * 1024 * 1024
Digest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    digests: list[Digest] = Field(min_length=1, max_length=32)


class Suggestion(Metadata):
    answer: Literal["yes", "no", "unsure"]
    name: Label | None
    series: Label | None
    tag: list[Label] = Field(max_length=32)
    version: str = Field(pattern="^[0-9a-f]{12}$")


class Result(BaseModel):
    model_config = ConfigDict(extra="forbid")
    digest: Digest
    lease: str = Field(pattern="^[0-9a-f]{32}$")
    suggestion: Suggestion | None


@dataclass
class Job:
    state: Literal["queued", "running", "failed"]
    lease: str = ""
    deadline: float = 0


@dataclass(frozen=True)
class Waiting:
    entries: dict[str, "Entry"]
    accepted: Container[str]
    incomplete: bool


class Queue:
    """与人工操作共用 inbox 的锁。只有领取和提交时才需要原图，推理期间不持锁。"""
    def __init__(self, inbox: Path, moving: AbstractContextManager):
        # 独立于 .model.jsonl，旧版脚本不会把这些建议当作批量通过或退回的依据。
        self.folder = inbox / ".model-review"
        self.moving = moving
        self.inbox_revision = uuid4().hex
        self.revision = 0
        self.jobs: dict[str, Job] = {}
        self.results: dict[str, Suggestion] | None = None
        self.last_seen: float = -LEASE

    def discard(self, digest: str) -> None:
        # 即使随即撤销人工操作，旧租约也不能再次生效。
        self.inbox_revision = uuid4().hex
        self.jobs.pop(digest, None)
        self.revision += 1
        if self.results is not None:
            self.results.pop(digest, None)

    def _load(self, waiting: Iterable[str]) -> dict[str, Suggestion]:
        results = {}
        if self.folder.is_dir() and not self.folder.is_symlink():
            for digest in waiting:
                file = self.folder / f"{digest}.json"
                with suppress(OSError, ValidationError):
                    info = file.lstat()
                    if S_ISREG(info.st_mode) and info.st_size <= 16384:
                        results[digest] = Suggestion.model_validate_json(file.read_bytes())
        return results

    def add_suggestions(self, pictures: list[dict], revision: int) -> None:
        waiting = {p["digest"]: p for p in pictures if p["state"] == "waiting" and p.get("media_type") != "gif"}
        results = self._load(waiting)
        with self.moving:
            # 扫描图库期间可能有人提交结果或人工通过。旧快照不能覆盖新缓存。
            if revision == self.revision:
                self.results = results
            elif self.results is not None:
                results = self.results
            for digest in waiting.keys() & results.keys():
                waiting[digest]["suggestion"] = results[digest]

    def _save(self, digest: str, suggestion: Suggestion) -> None:
        self.folder.mkdir(exist_ok=True)
        if self.folder.is_symlink():
            raise OSError("审核建议目录不能是符号链接")
        with TemporaryDirectory(dir=self.folder) as temp:
            file = Path(temp) / "result.json"
            file.write_text(suggestion.model_dump_json(), encoding="utf8")
            file.replace(self.folder / f"{digest}.json")
        self.revision += 1
        if self.results is not None:
            self.results[digest] = suggestion

    def _expire(self) -> None:
        now = monotonic()
        for digest, job in self.jobs.items():
            if ((job.state == "running" and now >= job.deadline)
                    or (job.state == "queued" and now >= self.last_seen + LEASE)):
                self.jobs[digest] = Job("failed")

    def routes(self, *, cloud: bool, changing: Callable[[], AbstractContextManager],
               waiting: Callable[[], Waiting],
               verified: Callable[["Entry"], bytes | None]) -> APIRouter:
        router = APIRouter(prefix="/model-review")

        def operator(request: Request) -> bool:
            return cloud and getattr(request.state, "model_operator", False) is True

        def require_operator(request: Request):
            if not operator(request):
                raise HTTPException(403, "仅限指定的模型操作员")

        def require_worker(request: Request):
            require_operator(request)
            if getattr(request.state, "model_worker", False) is not True:
                raise HTTPException(403, "仅限已验证的模型设备")

        def candidate(scan: Waiting, digest: str) -> "Entry":
            entry = scan.entries.get(digest)
            if entry is None and scan.incomplete and digest not in scan.accepted:
                raise HTTPException(503, "暂时无法确认待审图片，请稍后重试")
            if not entry or entry.media_type == "gif" or not entry.width or not entry.height:
                raise HTTPException(409, "图片已处理或已改变，请刷新待审列表")
            if entry.size > MAX_IMAGE:
                raise HTTPException(413, "模型只处理不超过 32 MiB 的原图，仍可手动审核")
            return entry

        def image(scan: Waiting, digest: str) -> bytes:
            try:
                raw = verified(candidate(scan, digest))
            except OSError as exc:
                # 命中摘要缓存后，读取原图仍可能暂时失败。
                raise HTTPException(503, "暂时无法读取审核图片，请稍后重试") from exc
            if not raw or not raw.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
                raise HTTPException(409, "图片已处理或已改变，请刷新待审列表")
            return raw

        @router.get("")
        def status(request: Request):
            with self.moving:
                self._expire()
                # 重启后首次轮询可能早于 /inbox。扫描不完整时只返回本次可确认的建议，
                # 避免把暂时不可读的原图永久排除在缓存之外。
                results = self.results
                if results is None:
                    scan = waiting() if self.folder.is_dir() else None
                    results = self._load(key for key, entry in scan.entries.items()
                                         if entry.media_type == "static") if scan else {}
                    if scan is None or not scan.incomplete:
                        self.results = results
                return {"operator": operator(request), "connected": monotonic() < self.last_seen + ONLINE,
                        **({"inbox_revision": self.inbox_revision} if cloud else {}),
                        "jobs": {key: job.state for key, job in self.jobs.items()}, "results": results.copy()}

        @router.post("/start", dependencies=[Depends(require_operator)])
        def start(selection: Selection):
            with changing():
                self._expire()
                if monotonic() >= self.last_seen + ONLINE:
                    raise HTTPException(409, "模型设备未连接")
                active = {key for key, job in self.jobs.items() if job.state != "failed"}
                new = [key for key in dict.fromkeys(selection.digests) if key not in active]
                skipped = 0
                if new:
                    scan = waiting()
                    # GIFs remain available for human review and never occupy a queue slot.
                    skipped_gifs = {key for key in new if key in scan.entries and scan.entries[key].media_type == "gif"}
                    skipped = len(skipped_gifs)
                    new = [key for key in new if key not in skipped_gifs]
                    if len(active) + len(new) > MAX_JOBS:
                        raise HTTPException(429, "模型队列已满，请稍后重试")
                    for digest in new:
                        candidate(scan, digest)
                # 整批验证成功才入队。手动重试排到队尾，空间不足时只清理旧失败记录。
                for digest in new:
                    self.jobs.pop(digest, None)
                    self.jobs[digest] = Job("queued")
                for digest in list(self.jobs):
                    if len(self.jobs) <= MAX_JOBS:
                        break
                    if self.jobs[digest].state == "failed":
                        del self.jobs[digest]
                return {"queued": len(new), **({"skipped": skipped} if skipped else {})}

        @router.post("/heartbeat", dependencies=[Depends(require_worker)])
        def heartbeat():
            # 慢推理期间维持设备在线，不领取新图，也不延长任何任务的期限。
            with self.moving:
                self._expire()
                self.last_seen = monotonic()
            return Response(status_code=204)

        @router.post("/claim", dependencies=[Depends(require_worker)])
        def claim():
            with self.moving:
                self._expire()
                self.last_seen = monotonic()
                if not any(job.state == "queued" for job in self.jobs.values()):
                    return Response(status_code=204)
            with changing():
                pending = [key for key, job in self.jobs.items() if job.state == "queued"]
                if pending:
                    scan = waiting()
                    unavailable = None
                    for digest in pending:
                        try:
                            raw = image(scan, digest)
                        except HTTPException as exc:
                            if exc.status_code == 503:
                                # 保留原排队位置，继续尝试本轮其余图片。
                                unavailable = exc
                            else:
                                self.discard(digest)
                            continue
                        lease = uuid4().hex
                        self.jobs[digest] = Job("running", lease, monotonic() + LEASE)
                        return Response(raw, media_type="image/png" if raw.startswith(b"\x89PNG") else "image/jpeg",
                                        headers={"X-Naiwa-Digest": digest, "X-Naiwa-Lease": lease})
                    if unavailable is not None:
                        raise unavailable
                return Response(status_code=204)

        @router.post("/result", dependencies=[Depends(require_worker)])
        def result(answer: Result):
            digest = answer.digest
            with changing():
                self._expire()
                job = self.jobs.get(digest)
                if not job or job.state != "running" or job.lease != answer.lease:
                    raise HTTPException(409, "任务已失效，请重新领取")
                scan = waiting()
                try:
                    image(scan, digest)
                except HTTPException as exc:
                    if exc.status_code != 503:
                        self.discard(digest)
                    raise
                if monotonic() >= job.deadline:
                    self.jobs[digest] = Job("failed")
                    raise HTTPException(409, "任务已超时，请重新领取")
                # 设备可在推理进程退出后重发已算好的结果。只有领取和心跳能证明仍可接单。
                if answer.suggestion is None:
                    # 推理失败可由人工重跑。重新运行失败不覆盖旧建议。
                    self.jobs[digest] = Job("failed")
                else:
                    try:
                        self._save(digest, answer.suggestion)
                    except OSError as exc:
                        # 暂时写入失败，设备可用原凭证重发，不能延长任务期限。
                        raise HTTPException(503, "暂时无法保存模型建议") from exc
                    del self.jobs[digest]
                return Response(status_code=204)

        return router
