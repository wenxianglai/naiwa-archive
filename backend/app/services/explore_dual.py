"""探索页从收录时生成的特征取两组相似对的并集。"""
from collections import defaultdict
from contextlib import closing
import logging
from pathlib import Path
import sqlite3
from subprocess import SubprocessError
from threading import Lock, Thread
from time import monotonic

import numpy as np
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database import begin_api_request
from app.models import ArchiveItem
from app.services.explore_features import read_features, read_version
from app.services.explore_neighbors import Result, Vectors, _pairs
from app.services.explore_rebuild import RETRY_SECONDS, run_model

log = logging.getLogger(__name__)


class DualExploreIndex:
    def __init__(self, directory: Path):
        self.directory = directory
        self._lock = Lock()
        self._repair: Thread | None = None
        self._retry_at = 0.0
        self._version = b""
        self._vectors: dict[str, np.ndarray] = {}
        self._prefix: list[tuple[int, str]] = []
        self._pairs: dict[int, list[int]] = {}

    def _repair_missing(self, root: Path) -> None:
        if (self._repair and self._repair.is_alive()) or monotonic() < self._retry_at:
            return

        def repair() -> None:
            try:
                self.directory.mkdir(parents=True, exist_ok=True)
                # 多个 API 进程共享这个锁。收录单张图片不需要等全库推理。
                with closing(sqlite3.connect(self.directory / "repair.lock", timeout=0)) as lock:
                    lock.execute("BEGIN IMMEDIATE")
                    run_model("precompute_explore.py", ["--visible-only"], {
                        "NAIWA_STORAGE": str(root), "NAIWA_EXPLORE_DUAL_DIR": str(self.directory),
                    })
            except (OSError, SubprocessError, sqlite3.Error) as error:
                if getattr(error, "sqlite_errorcode", None) != sqlite3.SQLITE_BUSY:
                    log.exception("探索页双模型补齐失败，将稍后重试")
                    self._retry_at = monotonic() + RETRY_SECONDS

        self._repair = Thread(target=repair, daemon=True, name="explore-dual-repair")
        self._repair.start()

    def snapshot(self, engine: Engine, root: Path, *, rebuilding: bool = False) -> tuple[Result, list[int] | None]:
        with self._lock:
            with Session(engine) as db:
                begin_api_request(db, write=False)
                rows = db.execute(select(ArchiveItem.id, ArchiveItem.sha256).where(ArchiveItem.visible("static"))
                                  .order_by(ArchiveItem.id.desc()))
                gallery = [(i, digest) for i, digest in rows]
            if not gallery:
                self._vectors.clear()
                return self._result([], 0), None
            version = read_version(self.directory)
            if version != self._version:
                self._vectors.clear()
                self._prefix = []
                self._pairs = {}
                self._version = version
            live = {digest for _, digest in gallery}
            for digest in self._vectors.keys() - live:
                del self._vectors[digest]

            for count, (_, digest) in enumerate(gallery):
                if digest in self._vectors:
                    continue
                features = read_features(self.directory, version, digest) if version else None
                if features is None:
                    self._repair_missing(root)
                    break
                self._vectors[digest] = features
            else:
                return self._result(gallery, len(gallery)), None

            # 缺少任意一套特征就停在此图之前。首屏只开放 6、16 张，之后只开放整页。
            count = count // 40 * 40 if count >= 40 else 16 if count >= 16 else 6 if count >= 6 else 0
            prefix = gallery[:count]
            return self._result(prefix, len(gallery)), [i for i, _ in prefix]

    def _result(self, prefix: list[tuple[int, str]], total: int) -> Result:
        if prefix != self._prefix:
            pairs: dict[int, set[int]] = defaultdict(set)
            for side in (0, 1):
                vectors: Vectors = {i: self._vectors[key][side] for i, key in prefix}
                for i, j in _pairs(vectors):
                    pairs[i].add(j)
            self._pairs = {i: sorted(matches) for i, matches in pairs.items()}
            self._prefix = prefix
        return self._pairs, total, len(prefix)
