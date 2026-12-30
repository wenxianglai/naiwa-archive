"""Adds pictures to the inbox folder, matches the waiting ones against the library, and triages them.

An entry is identified by the SHA-256 of its bytes, not by its path, so the PUT route
never builds a path from client input: it looks the digest up among the files on disk.
"""
import hashlib
import json
import os
import re
from collections.abc import Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from stat import S_ISREG
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Literal, TypeVar, get_args
from uuid import uuid4

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import Response
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.engine import Engine, Row
from sqlalchemy.orm import Session, raiseload

from admin import crawler, restore
from admin.downloads import (
    Download, Downloads, Preview, dimensions, source_folder, source_records, source_titles, static_png,
)
from admin.manage import validated_image
from admin.analysis import Analyzer
from admin.opinions import add_opinions, current_review_version, save_opinion
from app.database import begin_request
from app.models import ArchiveItem as Item, MemeTag, RestoreSource, Series, Tag
from app.services.ingest import Metadata, decode, ingest, lock_writes, reserved_media
from scripts.import_images import natural_key
from scripts import crawl_store
from scripts.inbox_files import checked_file, move_copies, move_exclusive, move_without_overwrite, review_lock
from scripts.naiwahub import Candidate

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


def _fingerprints(files: list[tuple[Path, os.stat_result, T]], *,
                  skip_unreadable: bool = True) -> Iterator[tuple[Path, os.stat_result, T, Fingerprint]]:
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
                if not skip_unreadable:
                    raise
                continue
            with _CACHE_LOCK:
                if _CACHE.get(key) is result:
                    _CACHE[key] = value
        else:
            value = result
        yield path, stat, label, value


def file_digests(paths: Iterable[Path]) -> Iterator[tuple[Path, str]]:
    # 采集和入队查重需要完整的原图清单，读取失败时不能当作没有重复图。
    files = [(path, path.stat(), None) for path in paths]
    for path, _, _, picture in _fingerprints(files, skip_unreadable=False):
        yield path, picture[0]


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


def _file_name(name: str, extension: str) -> str:
    """The name of an added file, without what could lead out of the folder or hide it from `_is_picture`."""
    stem, suffix = os.path.splitext(name)
    if suffix.lower() not in PICTURE_SUFFIXES:
        suffix = f".{extension}"
    stem = FORBIDDEN.sub("_", stem).strip(" .")[:100]
    # 在 255 字节内为扩展名、重名后缀和临时文件名留出空间。
    stem = stem.encode("utf-8")[:230].decode("utf-8", errors="ignore")
    return f"{stem or '图片'}{suffix}"


@dataclass(frozen=True)
class Added:
    path: Path
    image: os.stat_result
    source: os.stat_result | None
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
        key = (str(path), stat.st_size, stat.st_mtime_ns)
        _CACHE.pop(key, None)
        _DIGESTS.pop(key, None)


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
    downloads = Downloads(root)
    collection = crawler.Jobs(root, inbox)
    router.get("/inbox/crawl")(collection.status)
    router.post("/inbox/crawl")(collection.start)
    router.post("/inbox/crawl/stop")(collection.stop)
    moving = Lock()
    added: dict[str, Added] = {}
    rejections: dict[str, Rejection] = {}
    previews: dict[str, Entry] = {}
    strip: dict[str, Entry] = {}

    def refresh(*, digest_only: bool = False) -> dict[str, Entry]:
        nonlocal previews
        entries = _scan(inbox, digest_only=digest_only)
        for digest, title in source_titles(inbox).items():
            if digest in entries:
                entries[digest] = replace(entries[digest], source_title=title)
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
            add_opinions(pictures, inbox, originals, root=root, light_models=light_models)
            if preview:
                return {**result, "pictures": [{"digest": p["digest"], "name": p["name"], "similar": p["similar"]}
                                                for p in pictures]}
            restore.add_reports(root, pictures)
            return {**result, "pictures": pictures}

    def save(name: str, raw: bytes, digest: str, source: Candidate | None = None,
             request: Download | None = None):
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
                return {"digest": digest, "state": "rejected" if entry.reason else "waiting", "added": False}
            added[digest] = _write(raw, inbox / _file_name(name, extension), digest, source)
            return {"digest": digest, "state": "waiting", "added": True, "undo_token": added[digest].token}

    @router.post("/inbox")
    def add(name: str, raw: bytes = Body(b"", media_type="application/octet-stream")):
        return save(name, raw, hashlib.sha256(raw).hexdigest())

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
        with validated_image(), Image.open(BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as image:
            image.thumbnail((192, 192))
            with ImageOps.exif_transpose(image).convert("RGBA") as small:
                buf = BytesIO()
                small.save(buf, "PNG")
                return Response(buf.getvalue(), media_type="image/png")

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
                    del added[digest]
                    removed.append(digest)
                except PermissionError:
                    retry.append(digest)
                except OSError:
                    continue
        return {"removed": removed, "retry": retry} if retry else {"removed": removed}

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
                add_opinions(waiting, inbox, originals, root=root, light_models=light_models)
                if (view["similar"], view["twin"], view.get("indexing", False)) != expected:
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
               expected_similar: int | None = None, expected_twin: str | None = None,
               expected_indexing: bool = False):
        with changing():
            expected = (expected_similar, expected_twin, expected_indexing) if bulk else None
            raw = waiting_image(digest, expected)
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
