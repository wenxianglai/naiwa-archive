"""Adds pictures to the inbox folder, matches the waiting ones against the library, and triages them.

An entry is identified by the SHA-256 of its bytes, not by its path, so the PUT route
never builds a path from client input: it looks the digest up among the files on disk.
"""
import hashlib
import json
import os
import re
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from stat import S_ISREG
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Literal, TypeVar, get_args
from uuid import uuid4

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import Response
from PIL import Image
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.engine import Engine, Row
from sqlalchemy.orm import Session, raiseload

from admin import restore
from admin.analysis import Analyzer
from admin.manage import validated_image
from admin.opinions import add_opinions, current_review_version, save_opinion
from app.database import begin_request
from app.models import ArchiveItem as Item, MemeTag, RestoreSource, Series, Tag
from app.services.ingest import Metadata, decode, ingest, lock_writes, reserved_media
from scripts.import_images import natural_key
from scripts.inbox_files import checked_file, move_copies, move_without_overwrite, review_lock

PICTURE_SUFFIXES = {".jpg", ".jpeg", ".png"}
REVIEW_PAGE_SIZE = 10
REJECTED = "退回"
Reason = Literal["不是奶蛙", "重复了", "太模糊", "带广告", "不合适"]
REASONS: tuple[str, ...] = get_args(Reason)
FORBIDDEN = re.compile(r'[\x00-\x1f<>:"/\\|?*]+')  # in a file name on Windows

Fingerprint = tuple[str, int | None, int, int]
T = TypeVar("T")
_CACHE: dict[tuple[str, int, int], Fingerprint | Future[Fingerprint]] = {}
_DIGESTS: dict[tuple[str, int, int], str] = {}
_CACHE_LOCK = Lock()
_PICTURES: dict[str, Fingerprint] = {}
_DECODERS = ThreadPoolExecutor(max_workers=8, thread_name_prefix="inbox")
_LOCKS = [Lock() for _ in range(64)]


class Triage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Reason | None = None
    waiting_only: bool = False
    takedown: bool = False
    expected_reason: Reason | None = None
    undo_token: str | None = None


@dataclass
class Rejection:
    token: str
    reason: Reason
    files: dict[Path, os.stat_result]


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    digests: list[str]


@dataclass(frozen=True)
class Entry:
    digest: str
    path: Path
    name: str
    size: int
    reason: str | None
    dhash: int | None
    width: int
    height: int
    imported_at: float
    other_reasons: tuple[str, ...] = ()


def _is_picture(entry: os.DirEntry) -> bool:
    return (not entry.name.startswith(".") and os.path.splitext(entry.name)[1].lower() in PICTURE_SUFFIXES
            and entry.is_file(follow_symlinks=False))


def _listing(folder: Path) -> list[os.DirEntry]:
    try:
        with os.scandir(folder) as it:
            pictures = [entry for entry in it if _is_picture(entry)]
    except OSError:
        return []
    return sorted(pictures, key=lambda entry: natural_key(Path(entry.name)))


def _candidates(folder: Path, pending_only: bool) -> list[tuple[os.DirEntry, str | None]]:
    found: list[tuple[os.DirEntry, str | None]] = [(entry, None) for entry in _listing(folder)]
    if pending_only:
        return found
    for reason in REASONS:
        found += [(entry, reason) for entry in _listing(folder / REJECTED / reason)]
    return found


def inspect_picture(raw: bytes) -> tuple[int | None, int, int]:
    try:
        with Image.open(BytesIO(raw)) as source:
            width, height = source.size
            source.draft("L", (128, 128))
            frame = source.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
            pixels = frame.tobytes()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError,
            Image.DecompressionBombWarning):
        return None, 0, 0
    bits = 0
    for row in range(8):
        offset = row * 9
        for col in range(8):
            bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
    return bits, width, height


def _digest(path: Path, stat: os.stat_result) -> str:
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if isinstance(cached, tuple):
            return cached[0]
        digest = _DIGESTS.get(key)
    if digest is None:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with _CACHE_LOCK:
            _DIGESTS[key] = digest
    return digest


def _fingerprint(path: Path) -> Fingerprint:
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    # 同一张图可能同时出现在待审、退回和图库中。只复用解码结果，每个文件仍独立核对内容。
    with _LOCKS[hash(digest) % len(_LOCKS)]:
        value = _PICTURES.get(digest)
        if value is None:
            value = _PICTURES[digest] = (digest, *inspect_picture(raw))
    return value


def _fingerprints(files: list[tuple[Path, os.stat_result, T]]) -> Iterator[tuple[Path, os.stat_result, T, Fingerprint]]:
    # 状态栏和审核页会同时扫描。共享进行中的读取，按原顺序返回以保留审核优先级。
    pending = []
    for path, stat, label in files:
        key = (str(path), stat.st_size, stat.st_mtime_ns)
        with _CACHE_LOCK:
            result = _CACHE.get(key)
            if result is None:
                result = _CACHE[key] = _DECODERS.submit(_fingerprint, path)
        pending.append((key, result))
    for (path, stat, label), (key, result) in zip(files, pending, strict=True):
        if isinstance(result, Future):
            try:
                value = result.result()
            except OSError:
                with _CACHE_LOCK:
                    if _CACHE.get(key) is result:
                        del _CACHE[key]
                continue
            with _CACHE_LOCK:
                if _CACHE.get(key) is result:
                    _CACHE[key] = value
        else:
            value = result
        yield path, stat, label, value


def _files(folder: Path, *, pending_only: bool = False, digest_only: bool = False) -> Iterator[Entry]:
    if pending_only or digest_only:
        for dir_entry, reason in _candidates(folder, pending_only):
            try:
                stat = dir_entry.stat()
                path = Path(dir_entry.path)
                digest = _digest(path, stat)
            except OSError:
                continue
            yield Entry(digest, path, dir_entry.name, stat.st_size, reason, None,
                        0, 0, getattr(stat, "st_birthtime", stat.st_mtime))
        return
    files = []
    for dir_entry, reason in _candidates(folder, pending_only):
        with suppress(OSError):
            files.append((Path(dir_entry.path), dir_entry.stat(), reason))
    for path, stat, reason, picture in _fingerprints(files):
        digest, dhash, width, height = picture
        yield Entry(digest, path, path.name, stat.st_size, reason, dhash,
                    width, height, getattr(stat, "st_birthtime", stat.st_mtime))


def _scan(folder: Path, *, pending_only: bool = False, digest_only: bool = False) -> dict[str, Entry]:
    entries: dict[str, Entry] = {}
    for entry in _files(folder, pending_only=pending_only, digest_only=digest_only):
        first = entries.setdefault(entry.digest, entry)
        # 待审目录先扫描。只有全部副本都已退回时才合并展示各自的原因。
        if first.reason and entry.reason and entry.reason not in (first.reason, *first.other_reasons):
            entries[entry.digest] = replace(first, other_reasons=(*first.other_reasons, entry.reason))
    return entries


def _shown_hashes(db: Session, root: Path) -> list[tuple[int, int]]:
    """(id, dhash) for every shown library picture whose original file can still be read."""
    files = []
    for item in db.scalars(select(Item).where(Item.visible()).options(raiseload("*"))):
        path = root / item.media_key("original")
        with suppress(OSError):
            files.append((path, path.stat(), item.id))
    return [(item_id, picture[1]) for _, _, item_id, picture in _fingerprints(files) if picture[1] is not None]


def _library(db: Session, root: Path) -> dict[str, Row]:
    """当前原图和替换前保留的原图都算已通过。相同内容优先使用当前记录。"""
    rows = db.execute(select(Item.sha256, Item.id, Item.name, Item.deleted_at,
                             Item.media_version, Item.media_owner_id, Item.merged_into_id)).all()
    by_id = {row.id: row for row in rows}
    library = {row.sha256: row for row in rows}
    for digest, item_id in db.execute(select(RestoreSource.sha256, RestoreSource.meme_id)):
        library.setdefault(digest, by_id[item_id])
    # 合并只交换文件引用。换图后，原文件可能已没有任何记录在使用。
    owners = {row.media_owner_id or row.id for row in rows}
    replaced = {row.media_owner_id or row.id for row in rows if row.media_version}
    replaced.update(by_id.keys() - owners)
    if replaced:
        files = []
        for entry in _listing(root / "original"):
            match = re.fullmatch(r"([0-9]+)(?:-[0-9a-f]{32})?\.(?:jpg|png)", entry.name)
            if match and (owner := int(match[1])) in replaced:
                with suppress(OSError):
                    files.append((Path(entry.path), entry.stat(), owner))
        for _, _, owner, picture in _fingerprints(files):
            library.setdefault(picture[0], by_id[owner])
    for digest, target_id in db.execute(reserved_media()):
        library[digest] = by_id[target_id]
    return {digest: by_id[row.merged_into_id or row.id] for digest, row in library.items()}


def _similar(dhash: int | None, shown: list[tuple[int, int]]) -> int | None:
    if dhash is None or not shown:
        return None
    distance, item_id = min(((dhash ^ item_hash).bit_count(), item_id) for item_id, item_hash in shown)
    return item_id if distance <= 6 else None


@lru_cache(maxsize=8192)
def _read_title(path: Path, modified_ns: int, size: int) -> str | None:
    record = json.loads(path.read_text(encoding="utf-8"))
    title = record["title"]
    if record["sha256"] == path.stem and isinstance(title, str) and title.strip():
        return title.strip()
    return None


def _source_titles(inbox: Path, digest: str | None = None) -> dict[str, str]:
    """只读取爬虫为对应图片保存的标题，不向审核页面返回来源网址。"""
    folder = inbox / ".sources"
    try:
        if folder.resolve() != inbox.resolve() / ".sources":
            return {}
        files = [folder / f"{digest}.json"] if digest else list(folder.glob("*.json"))
    except (OSError, RuntimeError):
        return {}
    titles = {}
    for path in files:
        try:
            info = path.lstat()
            if not S_ISREG(info.st_mode) or not re.fullmatch("[a-f0-9]{64}", path.stem):
                continue
            if title := _read_title(path, info.st_mtime_ns, info.st_size):
                titles[path.stem] = title
        except (OSError, KeyError, TypeError, ValueError):
            continue
    return titles


def _view(entry: Entry, meme: Row | None, shown: list[tuple[int, int]], titles: dict[str, str]) -> dict:
    # 单独下架不撤销审核记录。下架并退回的图片才按退回原因显示。
    accepted = meme if meme is not None and (meme.deleted_at is None or not entry.reason) else None
    state = "accepted" if accepted else "rejected" if entry.reason else "waiting"
    return {
        "digest": entry.digest, "name": entry.name, "bytes": entry.size, "state": state,
        **({"source_title": titles[entry.digest]} if entry.digest in titles else {}),
        "width": entry.width, "height": entry.height, "imported_at": entry.imported_at,
        "reason": "、".join((entry.reason, *entry.other_reasons)) if entry.reason and not accepted else None,
        "meme": accepted.id if accepted else None, "title": accepted.name if accepted else None,
        "similar": _similar(entry.dhash, shown) if state == "waiting" else None,
    }


def _media_type(path: Path) -> str:
    return "image/png" if path.suffix.lower() == ".png" else "image/jpeg"


def _file_name(name: str, extension: str) -> str:
    """The name of an added file, without what could lead out of the folder or hide it from `_is_picture`."""
    stem, suffix = os.path.splitext(name)
    if suffix.lower() not in PICTURE_SUFFIXES:
        suffix = f".{extension}"
    stem = FORBIDDEN.sub("_", stem).strip(" .")[:100]
    # 在 255 字节内为扩展名、重名后缀和临时文件名留出空间。
    stem = stem.encode("utf-8")[:230].decode("utf-8", errors="ignore")
    return f"{stem or '图片'}{suffix}"


def _write(raw: bytes, target: Path, digest: str) -> tuple[Path, os.stat_result]:
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent, prefix=".upload-") as folder:
            part = Path(folder) / "image"
            part.write_bytes(raw)
            identity = part.stat()
            return move_without_overwrite(part, target, digest), identity
    except OSError as exc:
        raise HTTPException(409, "存不进 inbox 文件夹，请检查磁盘空间和写入权限") from exc


def _forget(path: Path):
    # 外部工具替换图片时可能保留大小和修改时间，下一次刷新必须重新读。
    stat = path.stat()
    with _CACHE_LOCK:
        _CACHE.pop((str(path), stat.st_size, stat.st_mtime_ns), None)


def _verified(entry: Entry) -> bytes | None:
    with suppress(OSError):
        if S_ISREG(entry.path.lstat().st_mode):
            raw = entry.path.read_bytes()
            if hashlib.sha256(raw).hexdigest() == entry.digest:
                return raw
            _forget(entry.path)
    return None


def _relocate(paths: list[Path], digest: str, reason: str | None, inbox: Path) -> list[Path]:
    folder = inbox if reason is None else inbox / REJECTED / reason
    try:
        for path in paths:
            _forget(path)
        return move_copies(paths, folder, digest)
    except OSError as exc:
        raise HTTPException(409, "移动不了这个文件，可能正被别的程序使用。请稍后再试") from exc


def _with_hashes(entries: list[Entry]) -> Iterator[Entry]:
    # 文件有变化时不把新图的提示贴到旧图上。
    for entry in entries:
        if entry.reason:
            yield entry
            continue
        with suppress(OSError):
            digest, dhash, width, height = _fingerprint(entry.path, entry.path.stat())
            if digest == entry.digest:
                yield replace(entry, dhash=dhash, width=width, height=height)


def _accepted_page(db: Session, entries: list[Entry], library: dict[str, Row],
                   page: int, query: str, focus: str) -> dict:
    """按队列顺序分页。先在全部已通过图片里搜索，再定位链接指向的那一页。"""
    total = len(entries)
    words = query.strip().casefold()
    if words:
        labeled = {item_id for item_id, name in db.execute(
            select(MemeTag.meme_id, Tag.name).join(Tag, Tag.id == MemeTag.tag_id)
        ) if words in name.casefold()}
        labeled.update(item_id for item_id, name in db.execute(
            select(Item.id, Series.name).join(Series, Series.id == Item.series_id)
        ) if words in name.casefold())

        def matches(entry: Entry) -> bool:
            row = library[entry.digest]
            return row.id in labeled or words in f"{entry.name} {row.name or ''} NW-{row.id:06d}".casefold()

        entries = [entry for entry in entries if matches(entry)]
    size = REVIEW_PAGE_SIZE
    if focus:
        page = next((i // size for i, entry in enumerate(entries) if entry.digest == focus), 0)
    offset = min(page, max(0, len(entries) - 1) // size) * size
    pictures = [{**_view(entry, library[entry.digest], [], {}), "model": None, "twin": None}
                for entry in entries[offset:offset + size]]
    return {"pictures": pictures, "offset": offset, "total": len(entries), "accepted_total": total}


def count_waiting(inbox: Path, engine: Engine, root: Path) -> int:
    waiting = _scan(inbox, pending_only=True)
    if not waiting:
        return 0
    with Session(engine) as db:
        begin_request(db, write=False)
        return len(waiting.keys() - _library(db, root).keys())


def routes(root: Path, engine: Engine, inbox: Path, *, analyzer: Analyzer | None = None) -> APIRouter:
    router = APIRouter()
    light_models = analyzer.light_models if analyzer else None
    jobs = restore.Jobs(root)
    moving = Lock()
    added: dict[str, tuple[Path, os.stat_result]] = {}
    rejections: dict[str, Rejection] = {}
    previews: dict[str, Entry] = {}
    strip: dict[str, Entry] = {}

    def refresh(*, digest_only: bool = False) -> dict[str, Entry]:
        nonlocal previews
        entries = _scan(inbox, digest_only=digest_only)
        previews = entries
        return entries

    @contextmanager
    def changing():
        # 同一实例内先排队，跨实例和模型脚本共用文件锁。取得锁后再读取审核状态。
        try:
            with moving:
                inbox.mkdir(parents=True, exist_ok=True)
                with review_lock(inbox):
                    yield
        except OSError as exc:
            raise HTTPException(409, "暂时无法读取或锁定审核图片，请刷新后重试") from exc

    @router.get("/inbox")
    def listing(preview: Literal["waiting", "similar"] | None = None, review: bool = False,
                accepted_page: int | None = Query(None, ge=0), q: str = "", focus: str = ""):
        nonlocal strip
        if preview:
            entries = list(_scan(inbox, pending_only=True).values())
        else:
            scanned = refresh(digest_only=review or accepted_page is not None)
            entries = sorted(scanned.values(), key=lambda e: natural_key(e.path))
        with Session(engine) as db:
            begin_request(db, write=False)
            library = _library(db, root) if entries else {}
            result: dict[str, object] = {"folder": str(inbox)}
            if not preview and accepted_page is not None:
                accepted = [e for e in entries if e.digest in library]
                return _accepted_page(db, accepted, library, accepted_page, q, focus)
            if review and not preview:
                # 待审筛选和批量操作需要完整的待审信息，历史图片只统计数量。
                pending = [e for e in entries if e.digest not in library]
                result["accepted_total"] = len(entries) - len(pending)
                result["focus_accepted"] = focus in library and any(e.digest == focus for e in entries)
                entries = list(_with_hashes(pending))
            if preview:
                waiting_entries = [e for e in entries if e.digest not in library]
                entries = waiting_entries[:8]
                result["total"] = len(waiting_entries)
                if preview == "waiting" or not entries:
                    strip = {e.digest: e for e in entries}
                    return {**result, "pictures": [{"digest": e.digest, "name": e.name} for e in entries]}
                entries = list(_with_hashes(entries))
            waiting = any(entry.reason is None and entry.digest not in library for entry in entries)
            shown = _shown_hashes(db, root) if waiting else []
            titles = {} if preview else _source_titles(inbox)
            pictures = [_view(entry, library.get(entry.digest), shown, titles) for entry in entries]
            shown_ids = {item_id for item_id, _ in shown}
            originals = {digest: row.id for digest, row in library.items() if row.id in shown_ids}
            add_opinions(pictures, inbox, originals, root=root, light_models=light_models)
            if preview:
                return {**result, "pictures": [{"digest": p["digest"], "name": p["name"], "similar": p["similar"]}
                                                for p in pictures]}
            restore.add_reports(root, pictures)
            return {**result, "pictures": pictures}

    @router.post("/inbox")
    def add(name: str, raw: bytes = Body(b"", media_type="application/octet-stream")):
        with validated_image():
            extension, picture = decode(raw)
            picture.close()
        digest = hashlib.sha256(raw).hexdigest()
        with changing(), Session(engine) as db:
            entry = _scan(inbox).get(digest)
            item = _library(db, root).get(digest)
            if item is not None:
                return {"digest": digest, "state": "accepted", "added": False,
                        "meme": item.id, "deleted": item.deleted_at is not None}
            if entry is not None:
                return {"digest": digest, "state": "rejected" if entry.reason else "waiting", "added": False}
            added[digest] = _write(raw, inbox / _file_name(name, extension), digest)
            return {"digest": digest, "state": "waiting", "added": True}

    @router.post("/inbox/undo")
    def undo(change: Selection):
        """Deletes copies that `add` made. A file that came here another way stays, and so does a decided one."""
        removed = []
        with changing(), Session(engine) as db:
            begin_request(db, write=False)
            accepted = _library(db, root).keys()
            for digest in (added.keys() & change.digests) - accepted:
                path, uploaded = added[digest]
                try:
                    _forget(path)
                    with checked_file(path, digest) as staged:
                        if not os.path.samestat(uploaded, staged.stat()):
                            del added[digest]
                            continue
                        staged.unlink()
                    del added[digest]
                    removed.append(digest)
                except OSError:
                    continue  # Moved to 退回, or in use by another program.
        return {"removed": removed}

    @router.post("/inbox/restore-jobs")
    def start_restore(selection: Selection):
        with changing(), Session(engine) as db:
            selected = set(selection.digests) - _library(db, root).keys()
            files = {digest: entry.path.absolute() for digest, entry in _scan(inbox).items()
                     if digest in selected and entry.reason is None}
            return jobs.start(files)

    router.get("/inbox/restore-jobs")(jobs.status)
    router.post("/inbox/restore-jobs/{job_id}/stop")(jobs.stop)

    @router.get("/inbox/{digest}/image")
    def image(digest: str):
        entry = strip.get(digest) or previews.get(digest)
        raw = _verified(entry) if entry else None
        if raw is None:
            entry = refresh().get(digest)
            raw = _verified(entry) if entry else None
        if entry is None or raw is None:
            raise HTTPException(404, "找不到这张图片")
        return Response(raw, media_type=_media_type(entry.path))

    def waiting_image(digest: str, expected: tuple[int | None, str | None] | None = None) -> bytes:
        conflict = "图片已经处理过或已改变，请刷新审核列表"
        entries = _scan(inbox)
        entry = entries.get(digest)
        if entry is None or entry.reason is not None:
            raise HTTPException(409, conflict)
        with Session(engine) as db:
            library = _library(db, root)
            if digest in library:
                raise HTTPException(409, conflict)
            if expected is not None:
                # 前一张刚收录的图片也可能是本张的新重复项。
                shown = _shown_hashes(db, root)
                ids = {item_id for item_id, _ in shown}
                originals = {key: row.id for key, row in library.items() if row.id in ids}
                view = _view(entry, None, shown, {})
                waiting = [view if item.digest == digest else dict(digest=item.digest, state="waiting", similar=None)
                           for item in sorted(entries.values(), key=lambda e: natural_key(e.path))
                           if not item.reason and item.digest not in library]
                add_opinions(waiting, inbox, originals, root=root, light_models=light_models)
                if (view["similar"], view["twin"]) != expected:
                    raise HTTPException(409, "重复提示已变化，请重新预览")
        raw = _verified(entry)
        if raw is None:
            raise HTTPException(409, conflict)
        return raw

    @router.post("/inbox/{digest}/analyze")
    def analyze(digest: str):
        conflict = "图片已经处理过或已改变，请刷新审核列表"
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise HTTPException(404, "找不到这张图片")
        entry = previews.get(digest) or refresh().get(digest)
        if not entry or entry.reason or _verified(entry) is None:
            raise HTTPException(409, conflict)
        with Session(engine) as db:
            if digest in _library(db, root):
                raise HTTPException(409, conflict)
        if not analyzer:
            return {"status": "unavailable", "message": "当前服务未启用自动识别"}
        result = analyzer.request(digest, entry.path)
        if result["status"] != "ready":
            return result
        # 推理期间不持有审核锁。收到建议后，按最新状态确认当前图和对照图。
        with changing(), Session(engine) as db:
            entries = refresh()
            current = entries.get(digest)
            library = _library(db, root)
            if not current or current.reason or digest in library or _verified(current) is None:
                raise HTTPException(409, conflict)
            answer = result["row"]
            copy = answer.get("copy_of")
            other = entries.get(copy)
            item = library.get(copy)
            similar = item.id if item and item.deleted_at is None else _similar(current.dhash, _shown_hashes(db, root))
            twin = copy if not similar and not item and other and not other.reason and copy != digest else None
            if answer.get("review_version") != current_review_version(root, light_models):
                return {"status": "pending"}
            save_opinion(inbox, answer, light_models=light_models)
            return dict(status="ready", model=result["model"], similar=similar, twin=twin,
                        indexing=result["indexing"])

    @router.post("/inbox/{digest}/restore")
    def restore_waiting(digest: str):
        with jobs.checking(digest):
            with changing():
                raw = waiting_image(digest)
            return restore.preview(root, raw)

    @router.post("/inbox/{digest}/accept")
    def accept(digest: str, metadata: Metadata, restored: str | None = None, bulk: bool = False,
               expected_similar: int | None = None, expected_twin: str | None = None):
        with changing():
            raw = waiting_image(digest, (expected_similar, expected_twin) if bulk else None)
            if bulk:
                jobs.check_bulk(digest)
            with validated_image():
                if restored is None:
                    result = ingest(raw, metadata, root, engine)
                else:
                    preview = restore.read_preview(root, digest, restored)
                    result = ingest(preview, metadata, root, engine, previous=raw)
            if result.status != "imported":
                raise HTTPException(409, "图库中已有这张图片，请刷新审核列表")
            added.pop(digest, None)
            return result

    @router.put("/inbox/{digest}")
    def triage(digest: str, change: Triage):
        with changing(), Session(engine) as db:
            begin_request(db, write=False)
            copies = [entry for entry in _files(inbox) if entry.digest == digest]
            if not copies:
                raise HTTPException(404, "找不到这张图片")
            entry = copies[0]
            meme = _library(db, root).get(digest)
            titles = _source_titles(inbox, entry.digest)
            if change.waiting_only and (not change.reason or entry.reason or meme):
                raise HTTPException(409, "图片已离开待审队列，请刷新")
            if change.expected_reason or change.undo_token is not None:
                record = rejections.get(digest)
                if (not record or record.token != change.undo_token or record.reason != change.expected_reason
                        or change.reason or meme or entry.reason is None):
                    raise HTTPException(409, "退回状态已改变，请单独复核")
                paths = [copy.path for copy in copies if copy.reason == record.reason and copy.path in record.files]
                if len(paths) != len(record.files) or any(
                        not os.path.samestat(path.stat(), record.files[path]) for path in paths):
                    raise HTTPException(409, "退回的副本已改变，请单独复核")
            elif change.reason is None and entry.reason is None:
                return _view(entry, meme, _shown_hashes(db, root) if meme is None else [], titles)
            elif entry.reason is None and meme is not None:
                if not (change.takedown and change.reason):
                    raise HTTPException(409, "这张图片已经通过了，要下架请到图片页")
                if meme.deleted_at is None:
                    with Session(engine) as write_db, write_db.begin():
                        lock_writes(write_db)
                        item = write_db.get(Item, meme.id, with_for_update=True)
                        if item is None or item.merged_into_id is not None:
                            raise HTTPException(409, "这张图片已合并或不存在，请刷新")
                        if item.deleted_at is None:
                            item.deleted_at = datetime.now(timezone.utc)
                    meme = _library(db, root).get(digest)
                paths = [copy.path for copy in copies]
            elif change.reason is None:
                paths = [copy.path for copy in copies]
            elif entry.reason is not None and any(copy.reason == change.reason for copy in copies):
                paths = []
            else:
                paths = [copy.path for copy in copies if copy.reason == entry.reason]
            if paths:
                destinations = _relocate(paths, digest, change.reason, inbox)
                added.pop(digest, None)
                rejections.pop(digest, None)
                if change.waiting_only and change.reason:
                    rejections[digest] = Rejection(uuid4().hex, change.reason, {p: p.stat() for p in destinations})
            moved = refresh().get(digest)
            if moved is None or (moved.reason is None) != (change.reason is None):
                raise HTTPException(409, "文件已变化，请刷新审核列表后再试")
            shown = _shown_hashes(db, root) if change.reason is None and meme is None else []
            result = _view(moved, meme, shown, titles)
            if change.waiting_only:
                result["undo_token"] = rejections[digest].token
            return result

    return router
