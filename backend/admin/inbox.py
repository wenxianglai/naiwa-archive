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
from functools import partial
from io import BytesIO
from itertools import islice
from pathlib import Path
from stat import S_ISREG
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Literal, NamedTuple, TypeVar, get_args
from uuid import uuid4
from weakref import WeakValueDictionary

from fastapi import APIRouter, Depends, HTTPException, Query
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
from admin.uploads import PICTURE_SUFFIXES, STATIC_SUFFIXES, archive_upload, check_format, read_picture
from app.database import begin_request
from app.light_models import light_models
from app.models import ArchiveItem as Item, RestoreSource
from app.schemas.archive import MediaType
from app.services.gif import GifTooLarge, is_gif
from app.services.ingest import Metadata, Result, decode, decode_archive, preview, reserved_media
from app.services.media import Extension
from scripts import crawl_store
from scripts.inbox_files import checked_file, move_copies, move_exclusive, move_without_overwrite, natural_key, review_lock
from scripts.naiwahub import Candidate

REJECTED = "退回"
Reason = Literal["不是奶蛙", "重复了", "太模糊", "带广告", "不合适"]
REASONS: tuple[str, ...] = get_args(Reason)
FORBIDDEN = re.compile(r'[\x00-\x1f<>:"/\\|?*]+')  # in a file name on Windows


class GifTiming(NamedTuple):
    frame_count: int
    duration_ms: int | None

    def fields(self) -> dict:
        return {"animated": self.frame_count > 1, "frame_count": self.frame_count, "duration_ms": self.duration_ms}


class Fingerprint(NamedTuple):
    digest: str
    dhash: int | None
    width: int
    height: int
    media_type: MediaType
    timing: GifTiming | None = None
    apng: bool = False


class _FileKey(NamedTuple):
    path: str
    size: int
    mtime_ns: int
    inbox: bool  # Only the inbox can retain an oversized GIF for manual rejection.


T = TypeVar("T")
_BATCH_SIZE = 64
_CACHE_LIMIT = 32768
_CACHE: OrderedDict[_FileKey, Fingerprint] = OrderedDict()
# 正在执行的任务、当前批次和候选区持有强引用。调用方提前结束时不再保留整批 Future。
_READS: WeakValueDictionary[_FileKey, Future[Fingerprint]] = WeakValueDictionary()
_CACHE_LOCK = Lock()
_PICTURES: OrderedDict[str, Fingerprint] = OrderedDict()
_DECODERS = ThreadPoolExecutor(max_workers=2 if os.getenv("NAIWA_PRODUCTION") == "1" else 8,
                              thread_name_prefix="inbox")
_LOCKS = [Lock() for _ in range(64)]


class Triage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Reason | None = None
    waiting_only: bool = False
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
    media_type: MediaType
    timing: GifTiming | None = None
    other_reasons: tuple[str, ...] = ()
    source_title: str | None = None
    apng: bool = False

    @property
    def can_analyze(self) -> bool:
        return self.media_type == "static" and not self.apng

    @property
    def can_reupload(self) -> bool:
        # A mismatched suffix can only be repaired by a copy that passes normal upload validation.
        return self.reason is None and self.media_type == "gif" and not self.width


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


def _inspect_gif(raw: bytes) -> tuple[int, int, GifTiming]:
    decoded = decode_archive(raw)
    with decoded.image as first:
        return first.width, first.height, GifTiming(decoded.frame_count, decoded.duration_ms)


class _UnsupportedAnimation(Exception):
    pass


def inspect_picture(raw: bytes, *, report_animation: bool = False) -> tuple[int | None, int, int]:
    try:
        if is_gif(raw):
            width, height, _ = _inspect_gif(raw)
            return None, width, height
        with Image.open(BytesIO(raw), formats=["JPEG", "PNG"]) as source:
            if source.get_format_mimetype() == "image/apng" or getattr(source, "is_animated", False):
                if report_animation:
                    raise _UnsupportedAnimation
                return None, 0, 0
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


def _picture(raw: bytes, digest: str) -> Fingerprint:
    # 同一张图可能同时出现在待审、退回和图库中。只复用解码结果，每个文件仍独立核对内容。
    with _LOCKS[hash(digest) % len(_LOCKS)]:
        with _CACHE_LOCK:
            value = _PICTURES.get(digest)
        if value is None:
            if is_gif(raw):
                width, height, timing = _inspect_gif(raw)
                value = Fingerprint(digest, None, width, height, "gif", timing)
            else:
                try:
                    value = Fingerprint(digest, *inspect_picture(raw, report_animation=True), "static")
                except _UnsupportedAnimation:
                    value = Fingerprint(digest, None, 0, 0, "static", apng=True)
            with _CACHE_LOCK:
                _PICTURES[digest] = value
                if len(_PICTURES) > _CACHE_LIMIT:
                    _PICTURES.popitem(last=False)
    return value


def _fingerprint(path: Path) -> Fingerprint:
    raw = read_picture(path)
    digest = hashlib.sha256(raw).hexdigest()
    try:
        return _picture(raw, digest)
    except ValueError:
        # 外部放入的坏 GIF 仍可人工退回，不能把失败结果当成校验成功的上传。
        return Fingerprint(digest, None, 0, 0, "gif")


def _inbox_fingerprint(path: Path) -> Fingerprint:
    try:
        return _fingerprint(path)
    except GifTooLarge:
        # The whole digest is needed for checked_file to verify the move. I/O errors still propagate.
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return Fingerprint(digest, None, 0, 0, "gif")


def _fingerprints(files: Iterable[tuple[Path, os.stat_result, T]], *,
                  inbox: bool = False, skip_unreadable: bool = True,
                  report: _ScanReport | None = None) -> Iterator[tuple[Path, os.stat_result, T, Fingerprint]]:
    # 缓存已满时暂存一批新结果，等遍历结束再替换最久未用的记录。
    # 否则顺序扫描比容量多一张图的目录时，每次未命中都会淘汰下一张图。
    deferred: OrderedDict[_FileKey, Future[Fingerprint]] = OrderedDict()
    remaining = iter(files)
    while batch := list(islice(remaining, _BATCH_SIZE)):
        yield from _read_batch(batch, deferred, inbox, skip_unreadable, report)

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
            read = _READS[key] = _DECODERS.submit(_inbox_fingerprint if key.inbox else _fingerprint, path)
        return read


def _read_batch(
    files: list[tuple[Path, os.stat_result, T]], deferred: OrderedDict[_FileKey, Future[Fingerprint]],
    inbox: bool, skip_unreadable: bool, report: _ScanReport | None,
) -> Iterator[tuple[Path, os.stat_result, T, Fingerprint]]:
    # 状态栏和审核页会同时扫描。共享进行中的读取，按原顺序返回以保留审核优先级。
    pending = []
    for path, stat, label in files:
        key = _FileKey(str(path), stat.st_size, stat.st_mtime_ns, inbox)
        pending.append((path, stat, label, key, _cached_or_submit(path, key)))
    for path, stat, label, key, result in pending:
        if isinstance(result, Future):
            try:
                value = result.result()
            except (OSError, ValueError):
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
        if picture.media_type == "static" and not picture.apng:
            yield path, picture.digest


def _files(folder: Path, *, pending_only: bool = False, report: _ScanReport | None = None) -> Iterator[Entry]:
    def files() -> Iterator[tuple[Path, os.stat_result, str | None]]:
        for dir_entry, reason in _candidates(folder, pending_only=pending_only, report=report):
            try:
                yield Path(dir_entry.path), dir_entry.stat(), reason
            except OSError:
                if report is not None:
                    report.incomplete = True

    for path, stat, reason, picture in _fingerprints(files(), inbox=True, report=report):
        digest, dhash, width, height, kind, timing, apng = picture
        if (kind == "gif") != (path.suffix.lower() == ".gif"):
            # A mismatched file placed directly in inbox can still be rejected by hand.
            kind, dhash, width, height, timing = "gif", None, 0, 0, None
        yield Entry(digest, path, path.name, stat.st_size, reason, dhash,
                    width, height, getattr(stat, "st_birthtime", stat.st_mtime), kind, timing, apng=apng)


def _group(copies: Iterable[Entry]) -> dict[str, Entry]:
    """_files lists waiting copies first. A rejected file must never stand in for one."""
    entries: dict[str, Entry] = {}
    for entry in copies:
        first = entries.setdefault(entry.digest, entry)
        if entry is first or (first.reason is None and entry.reason is not None):
            continue
        # A suffix conflict has zero dimensions even if these bytes decode under another name.
        if not first.width and entry.width:
            first, entry = entry, first
        if first.reason and entry.reason:
            reasons = dict.fromkeys((*first.other_reasons, entry.reason, *entry.other_reasons))
            first = replace(first, other_reasons=tuple(reason for reason in reasons if reason != first.reason))
        entries[first.digest] = first
    return entries


def _scan(folder: Path, *, pending_only: bool = False, report: _ScanReport | None = None) -> dict[str, Entry]:
    return _group(_files(folder, pending_only=pending_only, report=report))


def _shown_hashes(db: Session, root: Path) -> list[tuple[int, int]]:
    """(id, dhash) for every shown library picture whose original file can still be read."""
    def files() -> Iterator[tuple[Path, os.stat_result, int]]:
        stmt = select(Item).where(Item.visible("static")).options(raiseload("*")).execution_options(yield_per=500)
        for item in db.scalars(stmt):
            path = root / item.media_key("original")
            with suppress(OSError):
                yield path, path.stat(), item.id

    return [(item_id, picture.dhash) for _, _, item_id, picture in _fingerprints(files()) if picture.dhash is not None]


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
            match = re.fullmatch(r"([0-9]+)(?:-[0-9a-f]{32})?\.(?:jpg|png|gif)", entry.name)
            if match and (owner := int(match[1])) in replaced:
                with suppress(OSError):
                    files.append((Path(entry.path), entry.stat(), owner))
        for _, _, owner, picture in _fingerprints(files):
            library.setdefault(picture.digest, by_id[owner])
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


def _view(entry: Entry, meme: Row | None, shown: list[tuple[int, int]]) -> dict:
    # The library comes first: another window or an upload can add a picture that was rejected here.
    state = "accepted" if meme else "rejected" if entry.reason else "waiting"
    return {
        "digest": entry.digest, "name": entry.name, "bytes": entry.size, "state": state,
        "media_type": entry.media_type,
        **(entry.timing.fields() if entry.timing else {}),
        "width": entry.width, "height": entry.height, "imported_at": entry.imported_at,
        "reason": "、".join((entry.reason, *entry.other_reasons)) if entry.reason and not meme else None,
        "meme": meme.id if meme else None, "title": meme.name if meme else None,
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
    with _CACHE_LOCK:
        for inbox in (False, True):
            key = _FileKey(str(path), stat.st_size, stat.st_mtime_ns, inbox)
            _CACHE.pop(key, None)
            _READS.pop(key, None)


def _review_bytes(entry: Entry) -> bytes | None:
    if not entry.width:
        if entry.media_type == "gif":
            raise HTTPException(422, "GIF 损坏、超限或扩展名与内容不符")
        raise HTTPException(422, "请选择完整的静态 JPEG 或 PNG")
    return _verified(entry)


def _verified(entry: Entry, *, strict: bool = False) -> bytes | None:
    try:
        if S_ISREG(entry.path.lstat().st_mode):
            raw = read_picture(entry.path)
            if hashlib.sha256(raw).hexdigest() == entry.digest:
                return raw
            _forget(entry.path)
    except ValueError:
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
    models = model_review.Queue(inbox, state.moving)
    state.on_change = models.discard
    image_slots = asyncio.Semaphore(3)

    def model_waiting() -> model_review.Waiting:
        # 后续用户投稿经校验、隔离并转交同一待审目录后，也从这里领取，禁止按外部 URL 取图。
        # 单个文件暂不可读时，仍可核对其他摘要。缺失的摘要需要区分已入库和暂时未知。
        report = _ScanReport()
        try:
            entries = _scan(inbox, pending_only=True, report=report)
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

    def refresh() -> dict[str, Entry]:
        nonlocal previews
        entries = _scan(inbox)
        for digest, title in source_titles(inbox).items():
            if digest in entries:
                entries[digest] = replace(entries[digest], source_title=title)
        previews = entries
        return entries

    @router.get("/inbox")
    def status():
        # 扫描之前记住版本，保证其他管理员的并发操作会触发下一次刷新。
        inbox_revision, revision = models.inbox_revision, models.revision
        data = listing()
        models.add_suggestions(data["pictures"], revision)
        if cloud:
            data["inbox_revision"] = inbox_revision
        return data

    def listing():
        flags: dict[str, bool | str] = {}
        with Session(engine) as db:
            begin_request(db, write=False)
            entries = sorted(refresh().values(), key=lambda e: natural_key(e.path))
            library = _library(db, root) if entries else {}
            waiting = any(entry.can_analyze and entry.reason is None and entry.digest not in library
                          for entry in entries)
            shown = _shown_hashes(db, root) if waiting else []
            pictures = [_view(entry, library.get(entry.digest), shown) for entry in entries]
            shown_ids = {item_id for item_id, _ in shown}
            originals = {digest: row.id for digest, row in library.items() if row.id in shown_ids}
            add_opinions(pictures, inbox, originals, root=root, models=light)
            _add_drafts(inbox, pictures)
            if light:
                flags["light"] = True
            restore.add_reports(root, pictures)
        if pictures and analyzer and not cloud:
            flags["allow_local_analysis"] = True
        return {"folder": str(inbox), "pictures": pictures, **flags}

    def save(name: str, raw: bytes, digest: str, source: Candidate | None = None,
             request: Download | None = None, operation_id: str | None = None):
        facts = {}
        with validated_image(raw if source is None else b""):
            # Crawlers and third-party downloads keep their static-only decoder.
            extension: Extension
            if source is None and is_gif(raw):
                info = _picture(raw, digest)
                assert info.timing is not None
                facts = {"media_type": "gif", **info.timing.fields()}
                extension, actual = "gif", (info.width, info.height)
            else:
                extension, picture = decode(raw)
                with picture:
                    actual = picture.size
        expected = dimensions(source) if source else (0, 0)
        if expected != (0, 0) and sorted(actual) != sorted(expected):
            raise HTTPException(422, "图片尺寸与原件索引不符")
        with changing(), Session(engine) as db:
            entries = _scan(inbox)
            library = _library(db, root)
            if source and source.asset and digest not in entries and digest not in library:
                files = {d: e.path for d, e in entries.items() if e.can_analyze}
                for path, key in file_digests(Path(entry.path) for entry in _listing(root / "original")
                                              if Path(entry.name).suffix.lower() in STATIC_SUFFIXES):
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
            if entry is not None and (source is not None or not entry.can_reupload):
                previous = added.get(digest)
                if (not entry.reason and operation_id and previous and previous.operation_id == operation_id
                        and previous.path == entry.path):
                    with suppress(OSError):
                        if os.path.samestat(previous.image, entry.path.stat()):
                            return {"digest": digest, "state": "waiting", "added": True,
                                    "undo_token": previous.token, **facts}
                return {"digest": digest, "state": "rejected" if entry.reason else "waiting", "added": False, **facts}
            uploaded = _write(raw, inbox / _file_name(name, extension), digest, source)
            state.changed(digest, replace(uploaded, operation_id=operation_id))
            return {"digest": digest, "state": "waiting", "added": True, "undo_token": uploaded.token, **facts}

    @router.post("/inbox")
    def add(name: str, raw: bytes = Depends(archive_upload),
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
            waiting = [entry for digest, entry in _scan(inbox).items() if digest in selected and entry.reason is None]
            files = {e.digest: e.path.absolute() for e in waiting if e.can_analyze}
            if waiting and not files:
                raise HTTPException(422, "自动修复只支持完整的静态 JPEG 或 PNG，GIF 请直接人工审核")
            return jobs.start(files)

    router.get("/inbox/restore-jobs")(jobs.status)
    router.post("/inbox/restore-jobs/{job_id}/stop")(jobs.stop)

    def preview_copy(digest: str) -> tuple[Entry | None, bytes | None]:
        # New files can arrive outside the admin process without invalidating the listing.
        entry = previews.get(digest)
        if entry and not entry.reason and entry.width:
            raw = _verified(entry)
            if raw is not None:
                return entry, raw
        entry = refresh().get(digest)
        return entry, _review_bytes(entry) if entry else None

    def read_image(digest: str, thumbnail: bool):
        entry, raw = preview_copy(digest)
        if entry is None or raw is None:
            raise HTTPException(404, "找不到这张图片")
        if entry.media_type == "gif":
            if thumbnail:
                with validated_image(raw), decode_archive(raw).image as first:
                    return Response(preview(first, "png", 192), media_type="image/png")
            return Response(raw, media_type="image/gif")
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
            if expected is not None and not entry.can_analyze:
                if expected != (None, None, False):
                    raise HTTPException(409, "重复提示已变化，请重新预览")
            elif expected is not None:
                # 前一张刚收录的图片也可能是本张的新重复项。
                shown = _shown_hashes(db, root)
                ids = {item_id for item_id, _ in shown}
                originals = {key: row.id for key, row in library.items() if row.id in ids}
                view = _view(entry, None, shown)
                waiting = [view if item.digest == digest else dict(digest=item.digest, state="waiting", similar=None)
                           for item in sorted(entries.values(), key=lambda e: natural_key(e.path))
                           if not item.reason and item.digest not in library and item.can_analyze]
                add_opinions(waiting, inbox, originals, root=root, models=light)
                if (view["similar"], view["twin"], view.get("indexing", False)) != expected:
                    raise HTTPException(409, "重复提示已变化，请重新预览")
        raw = _review_bytes(entry)
        if raw is None:
            raise HTTPException(409, conflict)
        try:
            check_format(raw, entry.name)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return raw

    @router.post("/inbox/{digest}/analyze")
    def analyze(digest: str):
        if cloud:
            raise HTTPException(403, "云端不运行审核模型")
        conflict = "图片已经处理过或已改变，请刷新审核列表"
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise HTTPException(404, "找不到这张图片")
        entry, raw = preview_copy(digest)
        if not entry or entry.reason or raw is None:
            raise HTTPException(409, conflict)
        if entry.media_type == "gif":
            return {"status": "unavailable", "message": "GIF 仅支持人工审核"}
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
            if (not current or current.reason or not current.can_analyze
                    or digest in library or _verified(current) is None):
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
            if restored is not None and is_gif(raw):
                raise HTTPException(422, "GIF 不支持自动修复，请直接人工审核")
            with validated_image(raw):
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
        with changing(), Session(engine) as db:
            begin_request(db, write=False)
            copies = [entry for entry in _files(inbox) if entry.digest == digest]
            if not copies:
                raise HTTPException(404, "找不到这张图片")
            entry = _group(copies)[digest]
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
            elif entry.reason is None and meme is not None:
                raise HTTPException(409, "这张图片已经通过了，要下架请到图片页")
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
