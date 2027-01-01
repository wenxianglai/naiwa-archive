"""后台和命令行共用的轻量扫描。只追加角色建议，不修改图片、草稿或审核状态。"""
from collections import Counter
from collections.abc import Collection, Iterator
from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import subprocess
from threading import Event, Thread, Timer

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from admin.inbox import Entry, _files, _library, _verified
from admin.opinions import LIGHT_ANSWERS, Opinion, completed_answers
from app.database import PROJECT, begin_request
from app.light_models import light_python
from app.models import ArchiveItem
from app.services.ingest import matches_image
from scripts.ask_model import light_version, pictures_in
from scripts.inbox_files import review_lock

log = logging.getLogger("uvicorn.error")
INTERVAL = 15
BACKOFF = 60
SCRIPT = PROJECT / "backend/scripts/ask_model.py"


class LightReview:
    def __init__(self, root: Path, inbox: Path, models: Path, engine: Engine | None = None):
        self.root, self.inbox, self.models = root, inbox.resolve(), models.resolve()
        self.engine = engine
        self.stop = Event()
        self.worker: Thread | None = None
        self.process: subprocess.Popen[str] | None = None
        self.cursor = ""

    def start(self):
        self.worker = Thread(target=self._run, name="light-review", daemon=True)
        self.worker.start()

    def close(self):
        self.stop.set()
        child = self.process
        if child:
            child.kill()
        if self.worker:
            self.worker.join(timeout=4)

    def _run(self):
        while not self.stop.is_set():
            try:
                delay = INTERVAL if self._poll() else BACKOFF
            except Exception:
                if self.stop.is_set():
                    return
                log.warning("轻量扫描暂时中断，稍后重试", exc_info=True)
                delay = BACKOFF
            self.stop.wait(delay)

    def _pending(self, done: Collection[str] = ()) -> dict[str, Entry]:
        pending: dict[str, Entry] = {}
        for entry in _files(self.inbox, pending_only=True):
            if self.stop.is_set():
                return {}
            if entry.media_type == "static" and entry.digest not in done:
                pending.setdefault(entry.digest, entry)
        if not pending:
            return {}
        accepted: Collection[str]
        if self.engine is None:
            # 独立脚本沿用 --library 目录，不连接运行中的数据库。
            accepted = pictures_in(self.root / "original").keys()
        else:
            with Session(self.engine) as db:
                begin_request(db, write=False)
                accepted = _library(db, self.root).keys()
        return {key: entry for key, entry in pending.items() if key not in accepted}

    def _waiting(self, entry: Entry) -> bool:
        if self.stop.is_set() or _verified(entry) is None:
            return False
        if self.engine is None:
            return True
        with Session(self.engine) as db:
            begin_request(db, write=False)
            return db.scalar(select(ArchiveItem.id).where(matches_image(entry.digest)).limit(1)) is None

    @contextmanager
    def _detector(self) -> Iterator[subprocess.Popen[str]]:
        env = os.environ.copy()
        for key in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
            env.pop(key, None)
        with subprocess.Popen(
            [light_python(self.models), "-X", "utf8", str(SCRIPT), "--light", "--serve",
             "--models", str(self.models), "--inbox", str(self.inbox)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf8", env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as child:
            self.process = child
            try:
                yield child
            finally:
                child.kill()
                self.process = None

    def _ask(self, child: subprocess.Popen[str], entry: Entry) -> Opinion | None:
        assert child.stdin and child.stdout
        deadline = Timer(240, child.kill)
        deadline.daemon = True
        deadline.start()
        try:
            print(json.dumps([entry.digest, entry.name]), file=child.stdin, flush=True)
            line = child.stdout.readline(65536)
        finally:
            deadline.cancel()
        if not line:
            raise OSError("轻量推理进程已退出")
        return None if line.strip() == "null" else Opinion.model_validate_json(line)

    def _poll(self) -> bool:
        version = light_version(self.models)
        cache = self.inbox / LIGHT_ANSWERS
        if cache.is_symlink():
            raise OSError("审核缓存不能是符号链接")
        pending = self._pending(completed_answers(self.inbox, version))
        if not pending or self.stop.is_set():
            return True
        complete = True
        with self._detector() as child:
            # 若某张图让推理进程退出，下轮从下一张继续。
            for digest in sorted(pending, key=lambda key: (key <= self.cursor, key)):
                self.cursor = digest
                entry = pending[digest]
                if self.stop.is_set() or light_version(self.models) != version:
                    return False
                if not self._waiting(entry):
                    continue
                row = self._ask(child, entry)
                if not row or row.digest != digest or row.review_version != version:
                    complete = False
                    continue
                with review_lock(self.inbox):
                    if self.stop.is_set() or light_version(self.models) != version or cache.is_symlink():
                        return False
                    if not self._waiting(entry) or digest in completed_answers(self.inbox, version, digest):
                        continue
                    with cache.open("ab") as output:
                        output.write(b"\n" + row.model_dump_json(exclude_unset=True).encode() + b"\n")
        return complete

    def scan_once(self) -> int:
        complete = self._poll()
        answers = completed_answers(self.inbox, light_version(self.models))
        counts = Counter(answers.get(key) for key in self._pending())
        print(f"是奶蛙 {counts['yes']} 张，说不准 {counts['unsure']} 张，不是奶蛙 {counts['no']} 张，"
              f"未完成 {counts[None]} 张。所有图片仍需人工审核。")
        return 0 if complete else 1
