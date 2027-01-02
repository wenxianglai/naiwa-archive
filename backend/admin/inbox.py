"""Adds pictures to the inbox folder, matches the waiting ones against the library, and triages them.

An entry is identified by the SHA-256 of its bytes, not by its path, so the PUT route
never builds a path from client input: it looks the digest up among the files on disk.
"""
import asyncio
import hashlib
import json
import os
import re
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from functools import partial
from io import BytesIO
from itertools import islice
from pathlib import Path
from stat import S_ISREG
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Literal, TypeVar, get_args
from uuid import uuid4
from weakref import WeakValueDictionary

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import Response
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.engine import Engine, Row
from sqlalchemy.orm import Session, raiseload
from starlette.concurrency import run_in_threadpool

from admin import crawler, model_review, restore
from admin.downloads import (
    Download, Downloads, Preview, dimensions, source_folder, source_records, source_titles, static_png,
)
from admin.manage import validated_image
from admin.analysis import Analyzer
from admin.opinions import add_opinions, current_review_version, light_answers, save_opinion
from app.database import begin_request
from app.light_models import light_models
from app.models import ArchiveItem as Item, MemeTag, RestoreSource, Series, Tag
from app.services.ingest import Metadata, Result, decode, lock_writes, reserved_media
from scripts import crawl_store
from scripts.inbox_files import checked_file, move_copies, move_exclusive, move_without_overwrite, natural_key, review_lock
from scripts.naiwahub import Candidate

PICTURE_SUFFIXES = {".jpg", ".jpeg", ".png"}
REVIEW_PAGE_SIZE = 10
REJECTED = "退回"
Reason = Literal["不是奶蛙", "重复了", "太模糊", "带广告", "不合适"]
REASONS: tuple[str, ...] = get_args(Reason)
FORBIDDEN = re.compile(r'[\x00-\x1f<>:"/\\|?*]+')  # in a file name on Windows

Fingerprint = tuple[str, int | None, int, int]
T = TypeVar("T")
_BATCH_SIZE = 64
_CACHE_LIMIT = 32768
_FileKey = tuple[str, int, int]
_CACHE: OrderedDict[_FileKey, Fingerprint] = OrderedDict()
# 正在执行的任务、当前批次和候选区持有强引用。调用方提前结束时不再保留整批 Future。
_READS: WeakValueDictionary[_FileKey, Future[Fingerprint]] = WeakValueDictionary()
_DIGESTS: OrderedDict[_FileKey, str] = OrderedDict()
_CACHE_LOCK = Lock()
_PICTURES: OrderedDict[str, Fingerprint] = OrderedDict()
_DECODERS = ThreadPoolExecutor(max_workers=2 if os.getenv("NAIWA_PRODUCTION") == "1" else 8,
                              thread_name_prefix="inbox")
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


class UndoAdd(Selection):
    undo_tokens: dict[str, str] = Field(default_factory=dict)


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
    source_title: str | None = None


def _is_picture(entry: os.DirEntry) -> bool:
    return (not entry.name.startswith(".") and os.path.splitext(entry.name)[1].lower() in PICTURE_SUFFIXES
            and entry.is_file(follow_symlinks=False))


@dataclass
class _ScanReport:
    incomplete: bool = False


def _listing(folder: Path, *, report: _ScanReport | None = None) -> list[os.DirEntry]:
    pictures = []
    try:
        with os.scandir(folder) as it:
            for entry in it:
                try:
                    if _is_picture(entry):
                        pictures.append(entry)
                except OSError:
                    if report is not None:
                        report.incomplete = True
    except OSError:
        # 目录本身无法枚举时，不可根据部分目录结果领取或提交。
        if report is not None:
            raise
        return []
    return sorted(pictures, key=lambda entry: natural_key(Path(entry.name)))


def _candidates(folder: Path, *, pending_only: bool,
                report: _ScanReport | None) -> Iterator[tuple[os.DirEntry, str | None]]:
    for entry in _listing(folder, report=report):
        yield entry, None
    if not pending_only:
        for reason in REASONS:
            for entry in _listing(folder / REJECTED / reason):
                yield entry, reason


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
            if len(_DIGESTS) > _CACHE_LIMIT:
                _DIGESTS.popitem(last=False)
    return digest


def _fingerprint(path: Path) -> Fingerprint:
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    # 同一张图可能同时出现在待审、退回和图库中。只复用解码结果，每个文件仍独立核对内容。
    with _LOCKS[hash(digest) % len(_LOCKS)]:
        with _CACHE_LOCK:
            value = _PICTURES.get(digest)
        if value is None:
            value = (digest, *inspect_picture(raw))
            with _CACHE_LOCK:
                _PICTURES[digest] = value
                if len(_PICTURES) > _CACHE_LIMIT:
                    _PICTURES.popitem(last=False)
    return value


def _fingerprints(files: Iterable[tuple[Path, os.stat_result, T]], *,
                  skip_unreadable: bool = True,
                  report: _ScanReport | None = None) -> Iterator[tuple[Path, os.stat_result, T, Fingerprint]]:
    # 缓存已满时暂存一批新结果，等遍历结束再替换最久未用的记录。
    # 否则顺序扫描比容量多一张图的目录时，每次未命中都会淘汰下一张图。
    deferred: OrderedDict[_FileKey, Future[Fingerprint]] = OrderedDict()
    remaining = iter(files)
    while batch := list(islice(remaining, _BATCH_SIZE)):
        yield from _read_batch(batch, deferred, skip_unreadable, report)

    with _CACHE_LOCK:
        for key, read in deferred.items():
            if _READS.get(key) is read:
                del _READS[key]
                _CACHE[key] = read.result()
                if len(_CACHE) > _CACHE_LIMIT:
                    _CACHE.popitem(last=False)


def _cached_or_submit(path: Path, key: _FileKey) -> Fingerprint | Future[Fingerprint]:
    with _CACHE_LOCK:
        value = _CACHE.get(key)
        if value is not None:
            _CACHE.move_to_end(key)
            return value
        read = _READS.get(key)
        # 查重遇错会提前退出，可能还有本批次未消费的失败任务。恢复后要重新读取。
        if read is None or read.cancelled() or (read.done() and read.exception() is not None):
            read = _READS[key] = _DECODERS.submit(_fingerprint, path)
        return read


def _read_batch(
    files: list[tuple[Path, os.stat_result, T]], deferred: OrderedDict[_FileKey, Future[Fingerprint]],
    skip_unreadable: bool, report: _ScanReport | None,
) -> Iterator[tuple[Path, os.stat_result, T, Fingerprint]]:
    # 状态栏和审核页会同时扫描。共享进行中的读取，按原顺序返回以保留审核优先级。
    pending = []
    for path, stat, label in files:
        key = (str(path), stat.st_size, stat.st_mtime_ns)
        pending.append((path, stat, label, key, _cached_or_submit(path, key)))
    for path, stat, label, key, result in pending:
        if isinstance(result, Future):
            try:
                value = result.result()
            except OSError:
                with _CACHE_LOCK:
                    if _READS.get(key) is result:
                        del _READS[key]
                if not skip_unreadable:
                    raise
                if report is not None:
                    report.incomplete = True
                continue
            with _CACHE_LOCK:
                if _READS.get(key) is result:
                    if len(_CACHE) < _CACHE_LIMIT:
                        del _READS[key]
                        _CACHE[key] = value
                    else:
                        deferred[key] = result
                        if len(deferred) > _BATCH_SIZE:
                            deferred.popitem(last=False)
        else:
            value = result
        yield path, stat, label, value


def file_digests(paths: Iterable[Path]) -> Iterator[tuple[Path, str]]:
    # 采集和入队查重需要完整的原图清单，读取失败时不能当作没有重复图。
    files = ((path, path.stat(), None) for path in paths)
    for path, _, _, picture in _fingerprints(files, skip_unreadable=False):
        yield path, picture[0]


def _files(folder: Path, *, pending_only: bool = False, digest_only: bool = False,
           report: _ScanReport | None = None) -> Iterator[Entry]:
    def files() -> Iterator[tuple[Path, os.stat_result, str | None]]:
        for dir_entry, reason in _candidates(folder, pending_only=pending_only, report=report):
            try:
                yield Path(dir_entry.path), dir_entry.stat(), reason
            except OSError:
                if report is not None:
                    report.incomplete = True

    if digest_only or (pending_only and report is None):
        for path, stat, reason in files():
            try:
                yield Entry(_digest(path, stat), path, path.name, stat.st_size, reason, None,
                            0, 0, getattr(stat, "st_birthtime", stat.st_mtime))
            except OSError:
                if report is not None:
                    report.incomplete = True
        return
    for path, stat, reason, picture in _fingerprints(files(), report=report):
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
    def files() -> Iterator[tuple[Path, os.stat_result, int]]:
        stmt = select(Item).where(Item.visible()).options(raiseload("*")).execution_options(yield_per=500)
        for item in db.scalars(stmt):
            path = root / item.media_key("original")
            with suppress(OSError):
                yield path, path.stat(), item.id

    return [(item_id, picture[1]) for _, _, item_id, picture in _fingerprints(files()) if picture[1] is not None]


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
    # Most pairs are outside the threshold. Avoid a tuple allocation per pair.
    best_distance = 6
    best_id = None
    for item_id, item_hash in shown:
        distance = (dhash ^ item_hash).bit_count()
        if distance < best_distance or (distance == best_distance and (best_id is None or item_id < best_id)):
            best_distance, best_id = distance, item_id
    return best_id


def _accepted(entry: Entry, meme: Row | None) -> bool:
    # 单独下架不撤销审核记录。下架并退回的图片才按退回原因显示。
    return meme is not None and (meme.deleted_at is None or not entry.reason)


def _view(entry: Entry, meme: Row | None, shown: list[tuple[int, int]]) -> dict:
    accepted = meme if _accepted(entry, meme) else None
    state = "accepted" if accepted else "rejected" if entry.reason else "waiting"
    return {
        "digest": entry.digest, "name": entry.name, "bytes": entry.size, "state": state,
        "width": entry.width, "height": entry.height, "imported_at": entry.imported_at,
        "reason": "、".join((entry.reason, *entry.other_reasons)) if entry.reason and not accepted else None,
        "meme": accepted.id if accepted else None, "title": accepted.name if accepted else None,
        "similar": _similar(entry.dhash, shown) if state == "waiting" else None,
        **({"source_title": entry.source_title} if entry.source_title else {}),
    }


def _media_type(path: Path) -> str:
    return "image/png" if path.suffix.lower() == ".png" else "image/jpeg"


def _thumbnail(raw: bytes) -> Response:
    with validated_image(), Image.open(BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as image:
        image.thumbnail((192, 192))
        with ImageOps.exif_transpose(image).convert("RGBA") as small:
            small.info.clear()
            buf = BytesIO()
            small.save(buf, "PNG")
            return Response(buf.getvalue(), media_type="image/png")


def _file_name(name: str, extension: str) -> str:
    """The name of an added file, without what could lead out of the folder or hide it from `_is_picture`."""
    stem, suffix = os.path.splitext(name)
    if suffix.lower() not in PICTURE_SUFFIXES:
        suffix = f".{extension}"
    stem = FORBIDDEN.sub("_", stem).strip(" .")[:100]
    # 在 255 字节内为扩展名、重名后缀和临时文件名留出空间。
    stem = stem.encode("utf-8")[:230].decode("utf-8", errors="ignore")
    return f"{stem or '图片'}{suffix}"


def save_pending(inbox: Path, name: str, raw: bytes, digest: str, extension: str,
                 metadata: Metadata | None = None) -> tuple[Path, os.stat_result]:
    """持有审核锁时调用。先写草稿，再原子放入待审核图片，永不覆盖同名文件。"""
    target = inbox / _file_name(name, extension)
    with TemporaryDirectory(dir=inbox, prefix=".upload-") as folder:
        part = Path(folder) / "image"
        part.write_bytes(raw)
        identity = part.stat()
        if metadata and metadata.model_fields_set:
            drafts = inbox / ".drafts"
            drafts.mkdir(exist_ok=True)
            if drafts.resolve() != inbox.resolve() / ".drafts":
                raise ValueError("待审核草稿目录无效")
            draft = Path(folder) / "draft.json"
            draft.write_text(metadata.model_dump_json(exclude_unset=True), encoding="utf-8")
            record = drafts / f"{digest}.json"
            previous = Path(folder) / "previous.json"
            if os.path.lexists(record):
                if not S_ISREG(record.lstat().st_mode):
                    raise ValueError("待审核草稿文件无效")
                os.link(record, previous)
            try:
                draft.replace(record)
                return move_without_overwrite(part, target, digest), identity
            except (OSError, KeyboardInterrupt):
                # POSIX 可能在创建硬链接后、移除临时文件前中断。已入队的图片应保留新草稿。
                if part.exists() and part.stat().st_nlink == 1 and not draft.exists():
                    if previous.exists():
                        previous.replace(record)
                    else:
                        record.unlink(missing_ok=True)
                raise
        return move_without_overwrite(part, target, digest), identity


def _add_drafts(inbox: Path, pictures: list[dict]) -> None:
    drafts = inbox / ".drafts"
    if not drafts.is_dir() or drafts.resolve() != inbox.resolve() / ".drafts":
        return
    for picture in pictures:
        if picture["state"] != "waiting":
            continue
        path = drafts / f"{picture['digest']}.json"
        with suppress(OSError, ValueError):
            if S_ISREG(path.lstat().st_mode):
                metadata = Metadata.model_validate_json(path.read_bytes())
                picture["draft"] = metadata.model_dump(exclude_unset=True)


@dataclass(frozen=True)
class Added:
    path: Path
    image: os.stat_result
    source: os.stat_result | None
    operation_id: str | None = None
    token: str = field(default_factory=lambda: uuid4().hex)

    def remove_source(self, digest: str):
        if self.source:
            with suppress(OSError):
                info = source_folder(self.path.parent) / f"{digest}.json"
                if os.path.samestat(self.source, info.lstat()):
                    info.unlink()


def _write(raw: bytes, target: Path, digest: str, source: Candidate | None = None) -> Added:
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent, prefix=".upload-") as folder:
            part = Path(folder) / "image"
            part.write_bytes(raw)
            identity = part.stat()
            metadata = None
            if source is not None:
                sources = source_folder(target.parent)
                sources.mkdir(exist_ok=True)
                record = {**(source.asset or {}), "title": source.title, "page": source.page,
                          "url": source.url, "sha256": digest}
                if source.asset and source.asset["format"] == "webp":
                    record["original_sha256"] = source.asset["sha256"]
                    record["stored_format"] = "png"
                info = Path(folder) / "source.json"
                info.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
                identity_before_move = info.stat()
                with suppress(FileExistsError):
                    move_exclusive(info, sources / f"{digest}.json")
                    metadata = identity_before_move
            upload = Added(target, identity, metadata)
            try:
                return replace(upload, path=move_without_overwrite(part, target, digest))
            except OSError:
                upload.remove_source(digest)
                raise
    except OSError as exc:
        raise HTTPException(409, "存不进 inbox 文件夹，请检查磁盘空间和写入权限") from exc


def _forget(path: Path):
    # 外部工具替换图片时可能保留大小和修改时间，下一次刷新必须重新读。
    stat = path.stat()
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    with _CACHE_LOCK:
        _CACHE.pop(key, None)
        _READS.pop(key, None)
        _DIGESTS.pop(key, None)


def _verified(entry: Entry, *, strict: bool = False) -> bytes | None:
    try:
        if S_ISREG(entry.path.lstat().st_mode):
            raw = entry.path.read_bytes()
            if hashlib.sha256(raw).hexdigest() == entry.digest:
                return raw
            _forget(entry.path)
    except OSError as exc:
        if strict and not isinstance(exc, FileNotFoundError):
            raise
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
    files = []
    for entry in entries:
        if not entry.reason:
            with suppress(OSError):
                files.append((entry.path, entry.path.stat(), entry))
    checked = {}
    for _, _, entry, (digest, dhash, width, height) in _fingerprints(files):
        if digest == entry.digest:
            checked[digest] = replace(entry, dhash=dhash, width=width, height=height)
    for entry in entries:
        if entry.reason:
            yield entry
        elif entry.digest in checked:
            yield checked[entry.digest]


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
    pictures = [{**_view(entry, library[entry.digest], []), "model": None, "twin": None}
                for entry in entries[offset:offset + size]]
    return {"pictures": pictures, "offset": offset, "total": len(entries), "accepted_total": total}


def count_waiting(inbox: Path, engine: Engine, root: Path) -> int:
    waiting = {entry.digest for entry in _files(inbox, pending_only=True)}
    if not waiting:
        return 0
    with Session(engine) as db:
        begin_request(db, write=False)
        return len(waiting - _library(db, root).keys())


class ReviewState:
    """图库换图、待审操作和设备共用一把锁。先锁审核目录，再进入数据库事务。"""

    def __init__(self, inbox: Path):
        self.inbox = inbox
        self.moving = Lock()
        self.on_change: Callable[[str], None] | None = None
        self.added: dict[str, Added] = {}

    @contextmanager
    def changing(self, *, io_status: int = 409):
        try:
            with self.moving:
                self.inbox.mkdir(parents=True, exist_ok=True)
                with review_lock(self.inbox):
                    yield
        except OSError as exc:
            raise HTTPException(io_status, "暂时无法读取或锁定审核图片，请稍后重试") from exc

    @contextmanager
    def replacing(self, digest: str):
        with self.changing(io_status=503):
            yield
            # 仅在换图事务正常提交后、释放审核锁之前，作废旧凭证。
            self.changed(digest)

    def changed(self, digest: str, upload: Added | None = None) -> None:
        """在审核锁内先更新撤销凭证，再通知订阅待审变化的队列。"""
        if upload is None:
            self.added.pop(digest, None)
        else:
            self.added[digest] = upload
        if self.on_change is not None:
            self.on_change(digest)


def routes(root: Path, engine: Engine, state: ReviewState, *, approve: Callable[..., Result],
           analyzer: Analyzer | None = None, cloud: bool = False) -> APIRouter:
    inbox, changing = state.inbox, state.changing
    router = APIRouter()
    jobs = restore.Jobs(root)
    light = None if cloud else light_models()
    if light:
        analyzer = None
    downloads = Downloads(root)
    collection = crawler.Jobs(root, inbox)
    router.get("/inbox/crawl")(collection.status)
    router.post("/inbox/crawl")(collection.start)
    router.post("/inbox/crawl/stop")(collection.stop)
    added = state.added
    rejections: dict[str, Rejection] = {}
    previews: dict[str, Entry] = {}
    strip: dict[str, Entry] = {}
    models = model_review.Queue(inbox, state.moving)
    state.on_change = models.discard
    image_slots = asyncio.Semaphore(3)

    def model_waiting() -> model_review.Waiting:
        # 后续用户投稿经校验、隔离并转交同一待审目录后，也从这里领取，禁止按外部 URL 取图。
        # 单个文件暂不可读时，仍可核对其他摘要。缺失的摘要需要区分已入库和暂时未知。
        report = _ScanReport()
        entries: dict[str, Entry] = {}
        try:
            for entry in _files(inbox, pending_only=True, report=report):
                entries.setdefault(entry.digest, entry)
        except OSError as exc:
            raise HTTPException(503, "暂时无法读取审核图片，请稍后重试") from exc
        with Session(engine) as db:
            begin_request(db, write=False)
            library = _library(db, root)
        pending = {key: entry for key, entry in entries.items() if key not in library}
        return model_review.Waiting(pending, library.keys(), report.incomplete)

    router.include_router(models.routes(cloud=cloud, changing=partial(changing, io_status=503),
                                        waiting=model_waiting, verified=partial(_verified, strict=True)))

    @router.get("/inbox/scan")
    def scan_results():
        """轮询只读缓存，审核页只合并仍在待审列表中的摘要。"""
        version, answers = light_answers(inbox, light)
        if light is not None and version is None:
            return {"version": None, "answers": {}, "unavailable": True}
        return {"version": version, "answers": answers}

    def refresh(*, digest_only: bool = False) -> dict[str, Entry]:
        nonlocal previews
        entries = _scan(inbox, digest_only=digest_only)
        for digest, title in source_titles(inbox).items():
            if digest in entries:
                entries[digest] = replace(entries[digest], source_title=title)
        previews = entries
        return entries

    @router.get("/inbox")
    def status(preview: Literal["waiting", "similar"] | None = None, review: bool = False,
               accepted_page: int | None = Query(None, ge=0), q: str = "", focus: str = ""):
        # 扫描之前记住版本，保证其他管理员的并发操作会触发下一次刷新。
        inbox_revision, revision = models.inbox_revision, models.revision
        data = listing(preview, review, accepted_page, q, focus)
        if preview or accepted_page is not None:
            return data
        models.add_suggestions(data["pictures"], revision)
        if cloud:
            data["inbox_revision"] = inbox_revision
        return data

    def listing(preview: str | None, review: bool, accepted_page: int | None, q: str, focus: str):
        nonlocal strip
        flags: dict[str, bool | str] = {}
        if preview:
            entries = list(_scan(inbox, pending_only=True).values())
        else:
            scanned = refresh(digest_only=review or accepted_page is not None)
            entries = sorted(scanned.values(), key=lambda e: natural_key(e.path))
        with Session(engine) as db:
            begin_request(db, write=False)
            library = _library(db, root) if entries else {}
            result: dict[str, object] = {"folder": str(inbox)}
            if not preview and (review or accepted_page is not None):
                accepted = [e for e in entries if _accepted(e, library.get(e.digest))]
                if accepted_page is not None:
                    return _accepted_page(db, accepted, library, accepted_page, q, focus)
                approved = {e.digest for e in accepted}
                result["accepted_total"] = len(approved)
                result["focus_accepted"] = focus in approved
                entries = list(_with_hashes([e for e in entries if e.digest not in approved]))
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
            pictures = [_view(entry, library.get(entry.digest), shown) for entry in entries]
            shown_ids = {item_id for item_id, _ in shown}
            originals = {digest: row.id for digest, row in library.items() if row.id in shown_ids}
            add_opinions(pictures, inbox, originals, root=root, models=light)
            if preview:
                return {**result, "pictures": [{"digest": p["digest"], "name": p["name"], "similar": p["similar"]}
                                                for p in pictures]}
            _add_drafts(inbox, pictures)
            if light:
                flags["light"] = True
            restore.add_reports(root, pictures)
        if pictures and analyzer and not cloud:
            flags["allow_local_analysis"] = True
        return {**result, "pictures": pictures, **flags}

    def save(name: str, raw: bytes, digest: str, source: Candidate | None = None,
             request: Download | None = None, operation_id: str | None = None):
        with validated_image():
            extension, picture = decode(raw)
            actual = picture.size
            picture.close()
        expected = dimensions(source) if source else (0, 0)
        if expected != (0, 0) and sorted(actual) != sorted(expected):
            raise HTTPException(422, "图片尺寸与原件索引不符")
        with changing(), Session(engine) as db:
            entries = _scan(inbox)
            library = _library(db, root)
            if source and source.asset and digest not in entries and digest not in library:
                files = {d: e.path for d, e in entries.items()}
                for path, key in file_digests(Path(entry.path) for entry in _listing(root / "original")):
                    if key in library:
                        files.setdefault(key, path)
                similar = crawl_store.Similar()
                with closing(crawl_store.open_store(downloads.folder)) as cache, validated_image():
                    similar.index(cache, files)
                    match = similar.match(*crawl_store.sample(raw))
                    larger = match and similar.larger(match, *actual)
                    if request and request.decision:
                        if (not larger or request.existing != match
                                or hashlib.sha256(files[match].read_bytes()).hexdigest() != match):
                            raise HTTPException(409, "相似图片已变化，请重新预览")
                        if request.decision == "skip":
                            with cache:
                                cache.execute("INSERT OR REPLACE INTO dismissed VALUES(?,?)",
                                              (source.asset["sha256"], match))
                            digest = match
                    elif larger:
                        width, height = similar.size(match)
                        return {"state": "larger", "added": False, "digest": digest,
                                "width": actual[0], "height": actual[1],
                                "existing": {"digest": match, "width": width, "height": height}}
                    elif match:
                        if isinstance(source, crawl_store.Cached):
                            with cache:
                                cache.execute("INSERT OR REPLACE INTO matches VALUES(?,?)",
                                              (source.asset["sha256"], match))
                        digest = match
            entry = entries.get(digest)
            item = library.get(digest)
            if item is not None:
                return {"digest": digest, "state": "accepted", "added": False,
                        "meme": item.id, "deleted": item.deleted_at is not None}
            if entry is not None:
                previous = added.get(digest)
                if (not entry.reason and operation_id and previous and previous.operation_id == operation_id
                        and previous.path == entry.path):
                    with suppress(OSError):
                        if os.path.samestat(previous.image, entry.path.stat()):
                            return {"digest": digest, "state": "waiting", "added": True, "undo_token": previous.token}
                return {"digest": digest, "state": "rejected" if entry.reason else "waiting", "added": False}
            uploaded = _write(raw, inbox / _file_name(name, extension), digest, source)
            state.changed(digest, replace(uploaded, operation_id=operation_id))
            return {"digest": digest, "state": "waiting", "added": True, "undo_token": uploaded.token}

    @router.post("/inbox")
    def add(name: str, raw: bytes = Body(b"", media_type="application/octet-stream"),
            operation_id: str | None = Query(None, pattern=r"^[A-Za-z0-9_-]{1,80}$"),
            expected_digest: str | None = Query(None, pattern=r"^[0-9a-f]{64}$")):
        digest = hashlib.sha256(raw).hexdigest()
        if expected_digest is not None and digest != expected_digest:
            raise HTTPException(409, "图片在预检后已改变，请重新选择")
        return save(name, raw, digest, operation_id=operation_id)

    @router.post("/inbox/download/preview")
    def preview_download(request: Preview):
        with Session(engine) as db:
            known = _scan(inbox).keys() | _library(db, root).keys()
        originals = {record["original_sha256"] for digest, record in source_records(inbox)
                     if digest in known and isinstance(record.get("original_sha256"), str)}
        known.update(originals)
        known.update(crawl_store.dismissed(downloads.folder, known))
        return downloads.preview(request, known)

    @router.post("/inbox/download")
    def download(request: Download):
        if (request.decision is None) != (request.existing is None):
            raise HTTPException(422, "请同时提供处理方式和相似图片摘要")
        item, raw, digest = downloads.download(request.token)
        if item.asset and item.asset["format"] == "webp":
            with validated_image():
                raw = static_png(raw)
            digest = hashlib.sha256(raw).hexdigest()
        name = digest
        if isinstance(item, crawl_store.Cached):
            name = item.title + (".png" if raw.startswith(b"\x89PNG") else ".jpg")
        return save(name, raw, digest, item, request)

    @router.get("/inbox/download/{token}/thumbnail")
    def thumbnail(token: str):
        _, raw, _ = downloads.download(token, cached_only=True)
        return _thumbnail(raw)

    @router.post("/inbox/undo")
    def undo(change: UndoAdd):
        """只撤销本次加入且仍在待审的文件。同一张图重新加入后，旧请求失效。"""
        removed = []
        retry = []
        with changing(), Session(engine) as db:
            begin_request(db, write=False)
            accepted = _library(db, root).keys()
            for digest in (added.keys() & change.digests) - accepted:
                uploaded = added[digest]
                if change.undo_tokens.get(digest) != uploaded.token:
                    continue
                try:
                    _forget(uploaded.path)
                    with checked_file(uploaded.path, digest) as staged:
                        if not os.path.samestat(uploaded.image, staged.stat()):
                            del added[digest]
                            continue
                        staged.unlink()
                    uploaded.remove_source(digest)
                    state.changed(digest)
                    removed.append(digest)
                except PermissionError:
                    retry.append(digest)
                except OSError:
                    continue
        return {"removed": removed, "retry": retry} if retry else {"removed": removed}

    @router.post("/inbox/restore-jobs")
    def start_restore(selection: Selection):
        if cloud:
            raise HTTPException(403, "云端不运行修复模型，请直接人工审核")
        with changing(), Session(engine) as db:
            selected = set(selection.digests) - _library(db, root).keys()
            files = {digest: entry.path.absolute() for digest, entry in _scan(inbox).items()
                     if digest in selected and entry.reason is None}
            return jobs.start(files)

    router.get("/inbox/restore-jobs")(jobs.status)
    router.post("/inbox/restore-jobs/{job_id}/stop")(jobs.stop)

    def read_image(digest: str, thumbnail: bool):
        entry = strip.get(digest) or previews.get(digest)
        raw = _verified(entry) if entry else None
        if raw is None:
            entry = refresh().get(digest)
            raw = _verified(entry) if entry else None
        if entry is None or raw is None:
            raise HTTPException(404, "找不到这张图片")
        return _thumbnail(raw) if thumbnail else Response(raw, media_type=_media_type(entry.path))

    @router.get("/inbox/{digest}/image")
    async def image(digest: str, thumbnail: bool = False):
        async with image_slots:
            return await run_in_threadpool(read_image, digest, thumbnail)

    def waiting_image(digest: str, expected: tuple[int | None, str | None, bool] | None = None) -> bytes:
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
                view = _view(entry, None, shown)
                waiting = [view if item.digest == digest else dict(digest=item.digest, state="waiting", similar=None)
                           for item in sorted(entries.values(), key=lambda e: natural_key(e.path))
                           if not item.reason and item.digest not in library]
                add_opinions(waiting, inbox, originals, root=root, models=light)
                if (view["similar"], view["twin"], view.get("indexing", False)) != expected:
                    raise HTTPException(409, "重复提示已变化，请重新预览")
        raw = _verified(entry)
        if raw is None:
            raise HTTPException(409, conflict)
        return raw

    @router.post("/inbox/{digest}/analyze")
    def analyze(digest: str):
        if cloud:
            raise HTTPException(403, "云端不运行审核模型")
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
            if answer.get("review_version") != current_review_version(root):
                return {"status": "pending"}
            save_opinion(inbox, answer)
            return dict(status="ready", model=result["model"], similar=similar, twin=twin,
                        indexing=result["indexing"])

    @router.post("/inbox/{digest}/restore")
    def restore_waiting(digest: str):
        if cloud:
            raise HTTPException(403, "云端不运行修复模型，请直接人工审核")
        with jobs.checking(digest):
            with changing():
                raw = waiting_image(digest)
            return restore.preview(root, raw)

    @router.post("/inbox/{digest}/accept")
    def accept(digest: str, metadata: Metadata, restored: str | None = None, bulk: bool = False,
               expected_similar: int | None = None, expected_twin: str | None = None,
               expected_indexing: bool = False):
        with changing():
            expected = (expected_similar, expected_twin, expected_indexing) if bulk else None
            raw = waiting_image(digest, expected)
            if restored is not None and bulk:
                raise HTTPException(409, "修复图请单独审核")
            with validated_image():
                if restored is None:
                    result = approve(raw, metadata, root, engine)
                else:
                    preview = restore.read_repair(root, digest, restored, raw)
                    result = approve(preview, metadata, root, engine, previous=raw)
            if result.status != "imported":
                raise HTTPException(409, "图库中已有这张图片，请刷新审核列表")
            state.changed(digest)
            return result

    @router.put("/inbox/{digest}")
    def triage(digest: str, change: Triage):
        with changing(), Session(engine) as db, db.begin():
            if change.takedown:
                lock_writes(db)
            else:
                begin_request(db, write=False)
            copies = [entry for entry in _files(inbox) if entry.digest == digest]
            if not copies:
                raise HTTPException(404, "找不到这张图片")
            entry = copies[0]
            meme = _library(db, root).get(digest)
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
                return _view(entry, meme, _shown_hashes(db, root) if meme is None else [])
            elif change.reason and meme is not None and _accepted(entry, meme):
                if not change.takedown:
                    raise HTTPException(409, "这张图片已经通过了，要下架请到图片页")
                item = db.get(Item, meme.id, with_for_update=True)
                if (item is None or item.merged_into_id is not None or item.sha256 != digest
                        or _verified(entry) is None):
                    raise HTTPException(409, "原图已更换或合并，请到图片页核对")
                if item.deleted_at is None:
                    item.deleted_at = datetime.now(timezone.utc)
                    db.flush()
                    meme = _library(db, root).get(digest)
                paths = [copy.path for copy in copies if copy.reason != change.reason]
            elif change.reason is None:
                paths = [copy.path for copy in copies]
            elif entry.reason is not None and any(copy.reason == change.reason for copy in copies):
                paths = []
            else:
                paths = [copy.path for copy in copies if copy.reason == entry.reason]
            if paths:
                destinations = _relocate(paths, digest, change.reason, inbox)
                state.changed(digest)
                rejections.pop(digest, None)
                if change.waiting_only and change.reason:
                    rejections[digest] = Rejection(uuid4().hex, change.reason, {p: p.stat() for p in destinations})
            moved = refresh().get(digest)
            if moved is None or (moved.reason is None) != (change.reason is None):
                raise HTTPException(409, "文件已变化，请刷新审核列表后再试")
            shown = _shown_hashes(db, root) if change.reason is None and meme is None else []
            result = _view(moved, meme, shown)
            if change.waiting_only:
                result["undo_token"] = rejections[digest].token
            return result

    return router
