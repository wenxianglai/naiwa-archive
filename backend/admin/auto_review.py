"""后台补齐待审图片的模型建议，不改变审核状态。"""
from hashlib import sha256
import logging
from pathlib import Path
from stat import S_ISREG
from threading import Event, Thread

from pydantic import ValidationError
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from admin.analysis import Analyzer
from admin.inbox import Entry, _files, _library, _verified
from admin.opinions import ANSWERS, Opinion, save_opinion
from app.database import begin_request
from app.light_models import light_models
from scripts.inbox_files import review_lock

log = logging.getLogger("uvicorn.error")
INTERVAL = 15
BACKOFF = 60
BATCH_SIZE = 8


def _complete(inbox: Path, version: str, digest: str | None = None) -> set[str]:
    path = inbox / ANSWERS
    if path.is_symlink():
        raise OSError("审核缓存不能是符号链接")
    if not path.is_file():
        return set()
    key = digest.encode() if digest else None
    done = set()
    with path.open("rb") as rows:
        for raw in rows:
            if not raw.strip() or (key and key not in raw):
                continue
            try:
                row = Opinion.model_validate_json(raw)
            except ValidationError:
                continue
            # 以最后一条有效记录为准，未核验版本的旧建议和失败结果需重试。
            if not row.indexing and row.review_version == version:
                done.add(row.digest)
            else:
                done.discard(row.digest)
    return done


class AutoReview:
    def __init__(self, root: Path, inbox: Path, engine: Engine, analyzer: Analyzer):
        self.root, self.inbox = root, inbox
        self.engine, self.analyzer = engine, analyzer
        self.marker = root / "crawl/auto-review.enabled"
        self.model = root / "crawl/review.json"
        self.stop = Event()
        self.worker: Thread | None = None
        self.cursor = ""

    def _enabled(self) -> bool:
        if light_models():
            return False
        try:
            return S_ISREG(self.marker.lstat().st_mode) and self.model.is_file()
        except OSError:
            return False

    def start(self):
        if not self._enabled():
            return
        self.worker = Thread(target=self._run, daemon=True)
        self.worker.start()

    def close(self):
        self.stop.set()
        if self.worker:
            self.worker.join(timeout=4)

    def _run(self):
        while not self.stop.is_set() and self._enabled():
            try:
                delay = self._poll()
            except Exception:
                log.warning("后台识别暂时中断，稍后重试", exc_info=True)
                delay = BACKOFF
            self.stop.wait(delay)

    def _waiting(self, entry: Entry) -> bool:
        if self.stop.is_set() or not self._enabled() or _verified(entry) is None:
            return False
        with Session(self.engine) as db:
            begin_request(db, write=False)
            return entry.digest not in _library(db, self.root)

    def _poll(self) -> int:
        version = sha256(self.model.read_bytes()).hexdigest()
        done = _complete(self.inbox, version)
        pending: dict[str, Entry] = {}
        for entry in _files(self.inbox, pending_only=True):
            if self.stop.is_set():
                return INTERVAL
            if entry.digest not in done:
                pending.setdefault(entry.digest, entry)
        if not pending:
            return INTERVAL
        with Session(self.engine) as db:
            begin_request(db, write=False)
            for digest in _library(db, self.root):
                pending.pop(digest, None)

        # 每轮限量，按摘要轮转，索引未完成或单图失败都不会堵住后面的图。
        order = sorted(pending, key=lambda key: (key <= self.cursor, key))
        for digest in order[:BATCH_SIZE]:
            self.cursor = digest
            entry = pending[digest]
            if not self._waiting(entry):
                continue
            while not self.stop.is_set() and self._enabled():
                result = self.analyzer.request(digest, entry.path, background=True)
                if result["status"] != "pending":
                    break
                self.stop.wait(0.25)
            else:
                return INTERVAL
            if result["status"] != "ready":
                return BACKOFF
            row = result["row"]
            if row.get("digest") != digest or row.get("review_version") != version:
                return BACKOFF
            with review_lock(self.inbox):
                if sha256(self.model.read_bytes()).hexdigest() != version:
                    return INTERVAL
                if self._waiting(entry) and digest not in _complete(self.inbox, version, digest):
                    save_opinion(self.inbox, row)
        return INTERVAL
