"""Adds pictures to the inbox folder, matches the waiting ones against the library, and triages them.

An entry is identified by the SHA-256 of its bytes, not by its path, so the PUT route
never builds a path from client input: it looks the digest up among the files on disk.
"""
import hashlib
import os
import re
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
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
from admin.manage import validated_image
from admin.opinions import add_opinions, light_answers
from app.database import begin_request
from app.models import ArchiveItem as Item, RestoreSource
from app.services.ingest import Metadata, _store_approved, decode, reserved_media
from scripts.inbox_files import checked_file, move_copies, move_without_overwrite, natural_key, review_lock

PICTURE_SUFFIXES = {".jpg", ".jpeg", ".png"}
REJECTED = "退回"
Reason = Literal["不是奶蛙", "重复了", "太模糊", "带广告", "不合适"]
REASONS: tuple[str, ...] = get_args(Reason)
FORBIDDEN = re.compile(r'[\x00-\x1f<>:"/\\|?*]+')  # in a file name on Windows

Fingerprint = tuple[str, int | None, int, int]
T = TypeVar("T")
_CACHE: dict[tuple[str, int, int], Fingerprint | Future[Fingerprint]] = {}
_CACHE_LOCK = Lock()
_PICTURES: dict[str, Fingerprint] = {}
_DECODERS = ThreadPoolExecutor(max_workers=8, thread_name_prefix="inbox")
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


def _candidates(folder: Path, *, pending_only: bool) -> list[tuple[os.DirEntry, str | None]]:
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


def _files(folder: Path, *, pending_only: bool = False) -> Iterator[Entry]:
    files = []
    for dir_entry, reason in _candidates(folder, pending_only=pending_only):
        with suppress(OSError):
            files.append((Path(dir_entry.path), dir_entry.stat(), reason))
    for path, stat, reason, picture in _fingerprints(files):
        digest, dhash, width, height = picture
        yield Entry(digest, path, path.name, stat.st_size, reason, dhash,
                    width, height, getattr(stat, "st_birthtime", stat.st_mtime))


def _scan(folder: Path) -> dict[str, Entry]:
    entries: dict[str, Entry] = {}
    for entry in _files(folder):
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


def _view(entry: Entry, meme: Row | None, shown: list[tuple[int, int]]) -> dict:
    # The library comes first: another window or an upload can add a picture that was rejected here.
    state = "accepted" if meme else "rejected" if entry.reason else "waiting"
    return {
        "digest": entry.digest, "name": entry.name, "bytes": entry.size, "state": state,
        "width": entry.width, "height": entry.height, "imported_at": entry.imported_at,
        "reason": "、".join((entry.reason, *entry.other_reasons)) if entry.reason and not meme else None,
        "meme": meme.id if meme else None, "title": meme.name if meme else None,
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
            draft.replace(drafts / f"{digest}.json")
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


def count_waiting(inbox: Path, engine: Engine, root: Path) -> int:
    waiting = {entry.digest for entry in _files(inbox, pending_only=True)}
    if not waiting:
        return 0
    with Session(engine) as db:
        begin_request(db, write=False)
        return len(waiting - _library(db, root).keys())


def routes(root: Path, engine: Engine, inbox: Path, *, models: Path | None = None) -> APIRouter:
    router = APIRouter()
    jobs = restore.Jobs(root)
    moving = Lock()
    added: dict[str, tuple[Path, os.stat_result, str | None]] = {}
    rejections: dict[str, Rejection] = {}
    previews: dict[str, Entry] = {}

    def refresh() -> dict[str, Entry]:
        nonlocal previews
        entries = _scan(inbox)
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

    @router.get("/inbox/scan")
    def scan_results():
        """轮询只读缓存，审核页只合并仍在待审列表中的摘要。"""
        version, answers = light_answers(inbox, models)
        if models is not None and version is None:
            return {"version": None, "answers": {}, "unavailable": True}
        return {"version": version, "answers": answers}

    @router.get("/inbox")
    def listing():
        with Session(engine) as db:
            begin_request(db, write=False)
            entries = sorted(refresh().values(), key=lambda e: natural_key(e.path))
            library = _library(db, root) if entries else {}
            waiting = any(entry.reason is None and entry.digest not in library for entry in entries)
            shown = _shown_hashes(db, root) if waiting else []
            pictures = [_view(entry, library.get(entry.digest), shown) for entry in entries]
            shown_ids = {item_id for item_id, _ in shown}
            originals = {digest: row.id for digest, row in library.items() if row.id in shown_ids}
            add_opinions(pictures, inbox, originals, models=models)
            _add_drafts(inbox, pictures)
            restore.add_reports(root, pictures)
            return {"folder": str(inbox), "pictures": pictures}

    @router.post("/inbox")
    def add(name: str, raw: bytes = Body(b"", media_type="application/octet-stream"),
            operation_id: str | None = Query(None, pattern=r"^[A-Za-z0-9_-]{1,80}$")):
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
                retry = False
                if entry.reason is None and operation_id and digest in added:
                    path, uploaded, previous = added[digest]
                    with suppress(OSError):
                        retry = (previous == operation_id and path == entry.path
                                 and os.path.samestat(uploaded, path.stat()))
                return {"digest": digest, "state": "rejected" if entry.reason else "waiting", "added": retry}
            added[digest] = (*save_pending(inbox, name, raw, digest, extension), operation_id)
            return {"digest": digest, "state": "waiting", "added": True}

    @router.post("/inbox/undo")
    def undo(change: Selection):
        """Deletes copies that `add` made. A file that came here another way stays, and so does a decided one."""
        removed = []
        with changing(), Session(engine) as db:
            begin_request(db, write=False)
            accepted = _library(db, root).keys()
            for digest in (added.keys() & change.digests) - accepted:
                path, uploaded, _ = added[digest]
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
        entry = previews.get(digest)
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
                view = _view(entry, None, shown)
                waiting = [view if item.digest == digest else dict(digest=item.digest, state="waiting", similar=None)
                           for item in sorted(entries.values(), key=lambda e: natural_key(e.path))
                           if not item.reason and item.digest not in library]
                add_opinions(waiting, inbox, originals)
                if (view["similar"], view["twin"]) != expected:
                    raise HTTPException(409, "重复提示已变化，请重新预览")
        raw = _verified(entry)
        if raw is None:
            raise HTTPException(409, conflict)
        return raw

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
            jobs.check_idle(digest)
            if restored is not None and bulk:
                raise HTTPException(409, "修复图请单独审核")
            if restored is None:
                restore.require_scan(root, digest, bulk=bulk)
                with validated_image():
                    result = _store_approved(raw, metadata, root, engine)
            else:
                preview = restore.read_preview(root, digest, restored)
                restore.check_new_file(root, preview)
                with validated_image():
                    result = _store_approved(preview, metadata, root, engine, previous=raw)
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
                added.pop(digest, None)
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
