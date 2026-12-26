"""Adds pictures to the inbox folder, matches the waiting ones against the library, and triages them.

An entry is identified by the SHA-256 of its bytes, not by its path, so the PUT route
never builds a path from client input: it looks the digest up among the files on disk.
"""
import hashlib
import os
import re
from contextlib import suppress
from dataclasses import dataclass, replace
from io import BytesIO
from itertools import chain, count
from pathlib import Path
from threading import Lock
from typing import Literal, get_args

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.engine import Engine, Row
from sqlalchemy.orm import Session

from admin.manage import validated_image
from admin.opinions import add_opinions
from app.database import begin_request
from app.models import ArchiveItem as Item
from app.services.ingest import decode
from scripts.import_images import natural_key

PICTURE_SUFFIXES = {".jpg", ".jpeg", ".png"}
REJECTED = "退回"
Reason = Literal["不是奶蛙", "重复了", "太模糊", "带广告", "不合适"]
REASONS: tuple[str, ...] = get_args(Reason)
FORBIDDEN = re.compile(r'[\x00-\x1f<>:"/\\|?*]+')  # in a file name on Windows

# Keyed by (path, size, mtime), so an edited or replaced file is read again.
_CACHE: dict[tuple[str, int, float], tuple[str, int | None]] = {}


class Triage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Reason | None = None


class Undo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    digests: list[str]


@dataclass(frozen=True)
class Entry:
    digest: str
    path: Path
    name: str
    size: int
    reason: str | None  # The folder under 退回, None for the first level.
    dhash: int | None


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


def _candidates(folder: Path) -> list[tuple[os.DirEntry, str | None]]:
    found = [(entry, None) for entry in _listing(folder)]
    for reason in REASONS:
        found += [(entry, reason) for entry in _listing(folder / REJECTED / reason)]
    return found


def _dhash(raw: bytes) -> int | None:
    try:
        with Image.open(BytesIO(raw)) as source:
            source.draft("L", (128, 128))
            frame = source.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
            pixels = frame.tobytes()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError,
            Image.DecompressionBombWarning):
        return None
    bits = 0
    for row in range(8):
        offset = row * 9
        for col in range(8):
            bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
    return bits


def _fingerprint(path: Path, stat: os.stat_result) -> tuple[str, int | None]:
    """SHA-256 and difference hash, cached by path, size and mtime. Raises OSError if unreadable."""
    key = (str(path), stat.st_size, stat.st_mtime)
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    raw = path.read_bytes()
    value = (hashlib.sha256(raw).hexdigest(), _dhash(raw))
    _CACHE[key] = value
    return value


def _scan(folder: Path) -> dict[str, Entry]:
    """digest -> the winning file. The first level is read first, so a waiting file
    always wins over a rejected one with the same content."""
    entries: dict[str, Entry] = {}
    for dir_entry, reason in _candidates(folder):
        try:
            stat = dir_entry.stat()
            digest, dhash = _fingerprint(Path(dir_entry.path), stat)
        except OSError:
            continue
        if digest in entries:
            continue
        entries[digest] = Entry(digest, Path(dir_entry.path), dir_entry.name, stat.st_size, reason, dhash)
    return entries


def _shown_hashes(db: Session, root: Path) -> list[tuple[int, int]]:
    """(id, dhash) for every shown library picture whose original file can still be read."""
    pairs = []
    for item in db.scalars(select(Item).where(Item.deleted_at.is_(None))):
        path = root / item.media_key("original")
        try:
            stat = path.stat()
            _, dhash = _fingerprint(path, stat)
        except OSError:
            continue
        if dhash is not None:
            pairs.append((item.id, dhash))
    return pairs


def _replaced(db: Session, root: Path) -> dict[str, int]:
    """digest -> id for the old originals of shown pictures. The library keeps their files, and the inbox may too."""
    digests = {}
    for item_id in db.scalars(select(Item.id).where(Item.deleted_at.is_(None), Item.media_version.is_not(None))):
        for path in (root / "original").glob(f"{item_id}[-.]*"):
            with suppress(OSError):
                digests[_fingerprint(path, path.stat())[0]] = item_id
    return digests


def _similar(dhash: int | None, shown: list[tuple[int, int]]) -> int | None:
    if dhash is None or not shown:
        return None
    distance, item_id = min((bin(dhash ^ item_hash).count("1"), item_id) for item_id, item_hash in shown)
    return item_id if distance <= 6 else None


def _view(entry: Entry, meme: Row | None, shown: list[tuple[int, int]]) -> dict:
    # The library comes first: another window or an upload can add a picture that was rejected here.
    state = "accepted" if meme else "rejected" if entry.reason else "waiting"
    return {
        "digest": entry.digest, "name": entry.name, "bytes": entry.size, "state": state,
        "reason": entry.reason if state == "rejected" else None,
        "meme": meme.id if meme else None, "title": meme.name if meme else None,
        "similar": _similar(entry.dhash, shown) if state == "waiting" else None,
    }


def _media_type(path: Path) -> str:
    return "image/png" if path.suffix.lower() == ".png" else "image/jpeg"


def _free_path(folder: Path, name: str, digest: str) -> Path:
    """The name itself, or the first free one after it. Another file never gets overwritten."""
    stem, suffix = os.path.splitext(name)
    longer = f"{stem}-{digest[:8]}"
    stems = chain([stem, longer], (f"{longer}-{number}" for number in count(2)))
    return next(path for free in stems if not (path := folder / f"{free}{suffix}").exists())


def _file_name(name: str, extension: str) -> str:
    """The name of an added file, without what could lead out of the folder or hide it from `_is_picture`."""
    stem, suffix = os.path.splitext(name)
    if suffix.lower() not in PICTURE_SUFFIXES:
        suffix = f".{extension}"
    stem = FORBIDDEN.sub("_", stem).strip(" .")[:100]
    return f"{stem or '图片'}{suffix}"


def _write(raw: bytes, target: Path) -> None:
    part = target.with_name(f".{target.name}.part")  # The dot keeps a half-written file out of the queue.
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(raw)
        os.replace(part, target)
    except OSError as exc:
        raise HTTPException(409, "存不进 inbox 文件夹，请检查磁盘空间和写入权限") from exc


def _relocate(entry: Entry, reason: str | None, inbox: Path) -> Entry:
    folder = inbox if reason is None else inbox / REJECTED / reason
    target = _free_path(folder, entry.name, entry.digest)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        os.replace(entry.path, target)
    except OSError as exc:
        raise HTTPException(409, "移动不了这个文件，可能正被别的程序使用。请稍后再试") from exc
    return replace(entry, path=target, name=target.name, reason=reason)


def count_waiting(inbox: Path, engine: Engine) -> int:
    with Session(engine) as db:
        begin_request(db, write=False)
        digests = {sha256 for (sha256,) in db.execute(select(Item.sha256))}
        return sum(1 for entry in _scan(inbox).values() if entry.reason is None and entry.digest not in digests)


def routes(root: Path, engine: Engine, inbox: Path) -> APIRouter:
    router = APIRouter()
    moving = Lock()  # Between the check for a free name and the write, another request could take the name.
    added: dict[str, Path] = {}  # The files that `add` wrote since the server started, by digest.

    @router.get("/inbox")
    def listing():
        with Session(engine) as db:
            begin_request(db, write=False)
            entries = sorted(_scan(inbox).values(), key=lambda e: natural_key(e.path))
            library = {row.sha256: row for row in db.execute(select(Item.sha256, Item.id, Item.name))}
            shown = _shown_hashes(db, root)
            pictures = [_view(entry, library.get(entry.digest), shown) for entry in entries]
            shown_ids = {item_id for item_id, _ in shown}
            originals = {digest: row.id for digest, row in library.items() if row.id in shown_ids}
            add_opinions(pictures, inbox, _replaced(db, root) | originals)
            return {"folder": str(inbox), "pictures": pictures}

    @router.post("/inbox")
    def add(name: str, raw: bytes = Body(b"", media_type="application/octet-stream")):
        with validated_image():
            extension, picture = decode(raw)
            picture.close()
        digest = hashlib.sha256(raw).hexdigest()
        with moving, Session(engine) as db:
            entry = _scan(inbox).get(digest)
            item = db.scalar(select(Item).where(Item.sha256 == digest))
            if item is not None:
                return {"digest": digest, "state": "accepted", "added": False,
                        "meme": item.id, "deleted": item.deleted_at is not None}
            if entry is not None:
                return {"digest": digest, "state": "rejected" if entry.reason else "waiting", "added": False}
            path = _free_path(inbox, _file_name(name, extension), digest)
            _write(raw, path)
            added[digest] = path
            return {"digest": digest, "state": "waiting", "added": True}

    @router.post("/inbox/undo")
    def undo(change: Undo):
        """Deletes copies that `add` made. A file that came here another way stays, and so does a decided one."""
        removed = []
        with moving, Session(engine) as db:
            begin_request(db, write=False)
            accepted = set(db.scalars(select(Item.sha256)))
            for digest in (added.keys() & change.digests) - accepted:
                path = added[digest]
                try:
                    if _fingerprint(path, path.stat())[0] == digest:
                        path.unlink()
                        removed.append(digest)
                except OSError:
                    continue  # Moved to 退回, or in use by another program.
        return {"removed": removed}

    @router.get("/inbox/{digest}/image")
    def image(digest: str):
        entry = _scan(inbox).get(digest)
        if entry is None:
            raise HTTPException(404, "找不到这张图片")
        return FileResponse(entry.path, media_type=_media_type(entry.path))

    @router.put("/inbox/{digest}")
    def triage(digest: str, change: Triage):
        with moving, Session(engine) as db:
            begin_request(db, write=False)
            entry = _scan(inbox).get(digest)
            if entry is None:
                raise HTTPException(404, "找不到这张图片")
            meme = db.execute(select(Item.id, Item.name).where(Item.sha256 == digest)).first()
            if change.reason == entry.reason:
                shown = _shown_hashes(db, root) if entry.reason is None and meme is None else []
                return _view(entry, meme, shown)
            if entry.reason is None and meme is not None:
                raise HTTPException(409, "这张图片已经通过了，要下架请到图片页")
            moved = _relocate(entry, change.reason, inbox)
            shown = _shown_hashes(db, root) if change.reason is None and meme is None else []
            return _view(moved, meme, shown)

    return router
