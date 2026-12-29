import sqlite3
from collections import defaultdict
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from threading import Lock

import numpy as np
from PIL import Image, ImageOps
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, raiseload

from app.models import ArchiveItem

Gallery = dict[str, tuple[int, Path]]
Vectors = dict[int, np.ndarray]
FeatureGroups = dict[tuple[str, int], Vectors]
Stamp = tuple[int, int, int] | None
Result = tuple[dict[int, list[int]], int, int]
THEME_THRESHOLD = 0.60
PREVIEW_RMS_LIMIT = 0.05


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
            for name, version, data in db.execute("SELECT name, version, theme FROM pictures"):
                if name not in visible or not isinstance(version, str) or not version.strip() or not version.isprintable():
                    continue
                if not isinstance(data, bytes) or not data or len(data) % 4:
                    continue
                vector = np.frombuffer(data, np.float32)
                if abs(np.linalg.norm(vector) - 1) <= .001:
                    groups[version, vector.size][visible[name][0]] = vector
    except sqlite3.Error as error:
        # 写锁释放时文件时间可能没变，下一次请求需重试。
        return groups, getattr(error, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
    return groups, False


def _preview(path: Path) -> np.ndarray | None:
    try:
        with Image.open(path) as image:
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
    def __init__(self, cache: Path):
        self.cache = cache.absolute()
        self._lock = Lock()
        self._key: tuple[Gallery, Stamp, Stamp] | None = None
        self._result: Result = ({}, 0, 0)
        self._previews: dict[tuple[str, Path], np.ndarray] = {}

    def get(self, engine: Engine, root: Path) -> Result:
        with self._lock:
            with Session(engine) as db:
                if engine.dialect.name == "postgresql":
                    db.connection().exec_driver_sql("SET TRANSACTION READ ONLY")
                items = db.scalars(select(ArchiveItem).where(ArchiveItem.visible()).options(raiseload("*")))
                visible = {item.sha256: (item.id, root / item.media_key("320")) for item in items}

            key = visible, _stamp(self.cache), _stamp(Path(f"{self.cache}-wal"))
            if key != self._key:
                groups, retry = _features(self.cache, visible)
                self._result, missing = self._build(visible, groups)
                self._key = None if retry or missing else key
            return self._result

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
        if len(visible) > 1 and not any(len(group) == len(visible) for group in groups.values()):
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
