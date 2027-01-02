import logging
import sqlite3
from collections import defaultdict
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

import numpy as np
from PIL import Image, ImageOps
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, raiseload

from app.database import PROJECT, begin_api_request, setting
from app.models import ArchiveItem

Gallery = dict[str, tuple[int, Path]]
Vectors = dict[int, np.ndarray]
FeatureGroups = dict[tuple[str, int], Vectors]
Stamp = tuple[int, int, int] | None
Result = tuple[dict[int, list[int]], int, int]
THEME_THRESHOLD = 0.60
PREVIEW_RMS_LIMIT = 0.05


def explore_paths() -> tuple[Path, Path]:
    return (PROJECT / setting("NAIWA_EXPLORE_CACHE", "inbox/.similar.db"),
            PROJECT / setting("NAIWA_EXPLORE_RECOVERY_DIR", ".cache") / "explore-features.db")


def _stamp(path: Path) -> Stamp:
    try:
        info = path.stat()
        return info.st_ino, info.st_size, info.st_mtime_ns
    except OSError:
        return None


def _features(cache: Path, visible: Gallery) -> tuple[FeatureGroups, bool]:
    groups: FeatureGroups = defaultdict(dict)
    try:
        with closing(sqlite3.connect(cache.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
            db.text_factory = lambda value: value.decode("utf8", errors="surrogateescape")
            query = "SELECT name, version, theme FROM pictures"
            # 原模型缓存用 id 记录文件内容的摘要。精简快照只保存已核验的 name。
            if any(column[1].lower() == "id" for column in db.execute("PRAGMA table_info(pictures)")):
                query += " WHERE id IS name"
            for name, version, data in db.execute(query):
                if name not in visible or not isinstance(version, str) or not version.strip() or not version.isprintable():
                    continue
                if not isinstance(data, bytes) or not data or len(data) % 4:
                    continue
                vector = np.frombuffer(data, np.float32)
                if abs(np.linalg.norm(vector) - 1) <= .001:
                    groups[version, vector.size][visible[name][0]] = vector
    except sqlite3.Error as error:
        # 写锁释放时文件时间可能没变，下一次请求需重试。
        return defaultdict(dict), getattr(error, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
    return groups, False


def _save_snapshot(path: Path, visible: Gallery, groups: FeatureGroups) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    names = {i: digest for digest, (i, _) in visible.items()}
    with TemporaryDirectory(dir=path.parent) as folder:
        target = Path(folder) / "features.db"
        with closing(sqlite3.connect(target)) as db:
            db.execute("CREATE TABLE pictures (name TEXT, version TEXT, theme BLOB)")
            db.executemany("INSERT INTO pictures VALUES (?, ?, ?)", (
                (names[i], version, vector.tobytes())
                for (version, _), vectors in groups.items() for i, vector in vectors.items()
            ))
            db.commit()
        target.replace(path)


def _same_features(a: FeatureGroups, b: FeatureGroups) -> bool:
    if a.keys() != b.keys():
        return False
    for key, vectors in a.items():
        other = b[key]
        if vectors.keys() != other.keys() or any(not np.array_equal(t, other[i]) for i, t in vectors.items()):
            return False
    return True


def _complete(groups: FeatureGroups, visible: Gallery) -> bool:
    return any(len(group) == len(visible) for group in groups.values())


def _covers_newest(vectors: Vectors, visible: Gallery) -> bool:
    # 发布进度后可能又有新图上架或换图。缺少开头的任一张，前端就无法排出这一批。
    if not vectors:
        return False
    oldest = min(vectors)
    return all(i < oldest or i in vectors for i, _ in visible.values())


def _preview(path: Path) -> np.ndarray | None:
    try:
        with Image.open(path) as image:
            if image.format not in ("JPEG", "PNG") or image.get_format_mimetype() == "image/apng":
                return None
            image.draft("RGB", (16, 16))
            ImageOps.exif_transpose(image, in_place=True)
            if image.has_transparency_data:
                rgba = image.convert("RGBA")
                rgb = Image.new("RGB", image.size, (242, 242, 247))
                rgb.paste(rgba, mask=rgba.getchannel("A"))
            else:
                rgb = image.convert("RGB")
            return np.asarray(rgb.resize((8, 8)), dtype=np.float32).ravel() / 255
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def _pairs(features: Vectors, *, previews: bool = False) -> Iterator[tuple[int, int]]:
    if len(features) < 2:
        return
    ids = sorted(features)
    vectors = np.stack([features[i] for i in ids])
    if previews:
        norms = (vectors * vectors).sum(axis=1)
    for start in range(0, len(ids), 256):
        end = start + 256
        scores = vectors[start:end] @ vectors[:end].T
        if previews:
            close = norms[start:end, None] + norms[None, :end] - 2 * scores <= PREVIEW_RMS_LIMIT ** 2 * vectors.shape[1]
        else:
            close = scores >= THEME_THRESHOLD
        for i, row in enumerate(close, start):
            for j in np.flatnonzero(row[:i]):
                yield ids[i], ids[j]


class ExploreIndex:
    def __init__(self, cache: Path, recovery: Path | None = None):
        self.cache = cache.absolute()
        self.recovery = recovery if recovery and recovery.resolve() != cache.resolve() else None
        self._lock = Lock()
        self._key: tuple[Gallery, Stamp, Stamp, Stamp, Stamp, bool] | None = None
        self._result: Result = ({}, 0, 0)
        self._ready: list[int] | None = None
        self._previews: dict[tuple[str, Path], np.ndarray] = {}

    def _load(self, visible: Gallery, backup: Stamp) -> tuple[FeatureGroups, bool]:
        groups, retry = _features(self.cache, visible)
        if not self.recovery or not visible:
            return groups, retry
        saved, busy = _features(self.recovery, visible) if backup else ({}, False)
        if _complete(groups, visible):
            if not busy and not _same_features(groups, saved):
                try:
                    _save_snapshot(self.recovery, visible, groups)
                except (OSError, sqlite3.Error):
                    logging.getLogger(__name__).warning("无法保存探索页恢复文件", exc_info=True)
        else:
            # 只有同一模型覆盖全库时才更新副本。混用版本时仍需保留原来的跨组关系。
            for model, vectors in saved.items():
                for i, vector in vectors.items():
                    groups[model].setdefault(i, vector)
        return groups, retry or busy

    def get(self, engine: Engine, root: Path) -> Result:
        return self.snapshot(engine, root)[0]

    def snapshot(self, engine: Engine, root: Path, *, rebuilding: bool = False) -> tuple[Result, list[int] | None]:
        with self._lock:
            with Session(engine) as db:
                begin_api_request(db, write=False)
                items = db.scalars(select(ArchiveItem).where(ArchiveItem.visible("static")).options(raiseload("*")))
                visible = {item.sha256: (item.id, root / item.media_key("320")) for item in items}
            if not visible:
                self._key = self._ready = None
                self._previews.clear()
                self._result = ({}, 0, 0)
                return self._result, None

            backup = _stamp(self.recovery) if self.recovery else None
            primary = _stamp(self.cache)
            progress = (self.recovery.with_suffix(".building.db")
                        if rebuilding and self.recovery and not primary and not backup and visible else None)
            stamp = _stamp(progress) if progress else None
            # 只在冷启动且尚无进度文件时等待。每批进度都要按当前图库核对。
            shown = len(self._ready) if self._ready is not None else self._result[1]
            waiting = progress is not None and stamp is None and not shown
            key = visible, primary, _stamp(Path(f"{self.cache}-wal")), backup, stamp, waiting
            if key != self._key:
                vectors: Vectors = {}
                retry = False
                if progress and stamp:
                    # 进度快照中所有向量必须可比。没有共同模型的图片暂不参与排版。
                    partial, retry = _features(progress, visible)
                    vectors = next(iter(partial.values())) if len(partial) == 1 else {}
                if waiting or _covers_newest(vectors, visible):
                    pairs = defaultdict(list)
                    for i, j in _pairs(vectors):
                        pairs[i].append(j)
                    self._ready = sorted(vectors, reverse=True)
                    self._result = dict(pairs), len(visible), len(vectors)
                else:
                    groups, busy = self._load(visible, backup)
                    self._result, missing = self._build(visible, groups)
                    self._ready = None
                    retry = retry or busy or missing
                self._key = None if retry else key
            return self._result, self._ready

    def _build(self, visible: Gallery, groups: FeatureGroups) -> tuple[Result, bool]:
        models = defaultdict(set)
        pairs = defaultdict(set)
        for model, vectors in groups.items():
            for i in vectors:
                models[i].add(model)
            for i, j in _pairs(vectors):
                pairs[i].add(j)

        matched = len(models)
        missing = False
        if len(visible) > 1 and not _complete(groups, visible):
            previews, samples = {}, {}
            for digest, (i, path) in visible.items():
                key = digest, path
                sample = self._previews.get(key)
                if sample is None:
                    sample = _preview(path)
                if sample is not None:
                    previews[key] = sample
                    samples[i] = sample
            self._previews = previews
            missing = len(previews) != len(visible)
            for i, j in _pairs(samples, previews=True):
                if models[i].isdisjoint(models[j]):
                    pairs[i].add(j)

        return ({i: sorted(matches) for i, matches in pairs.items()}, len(visible), matched), missing
