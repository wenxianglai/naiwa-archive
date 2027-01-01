"""State transformations for local two-picture merges. Callers own the transaction."""
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.models import ArchiveItem as Item, DuplicateCandidate, MemeMerge, MergeLike, SimilarMeme, UserLike
from app.services.duplicates import fingerprint
from app.services.ingest import PREVIEW_SIZES
from app.services.labels import set_labels

Votes = dict[int, datetime]
MEDIA_FIELDS = ("sha256", "extension", "width", "height", "file_size", "media_version", "frame_count", "duration_ms")


def state(item: Item) -> dict:
    media = {field: getattr(item, field) for field in MEDIA_FIELDS}
    media["owner"] = item.media_owner_id or item.id
    return {"id": item.id, "name": item.name, "tag": item.tag, "series": item.series,
            "media": media, "legacy_likes": item.legacy_likes, "likes": item.likes}


def media_facts(media: dict) -> dict:
    """Static snapshots from before pg_0020 have no frame metadata."""
    if media["extension"] == "gif":
        return media
    return {"frame_count": 1, "duration_ms": None, **media}


def media_item(media: dict) -> Item:
    media = media_facts(media)
    return Item(id=media["owner"], **{k: media[k] for k in MEDIA_FIELDS})


def reserved_files(db: Session) -> list[Item]:
    query = select(MemeMerge.snapshot["after"]["media"]).where(MemeMerge.undone_at.is_(None))
    return [media_item(media) for media in db.scalars(query)]


def verify_media(db: Session, root: Path, ids: list[int], *pictures: dict) -> None:
    """Check both files even if the operator will use only one. Never mutate storage."""
    checked: set[str] = set()
    for picture in pictures:
        file = media_item(picture["media"])
        key = file.media_key("original")
        if key in checked:
            continue
        checked.add(key)
        for size in ("original", *PREVIEW_SIZES):
            path = root / file.media_key(size)
            try:
                if not path.is_file() or path.is_symlink() or path.parent.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                    raise ValueError
                if size == "original" and fingerprint(path) != file.sha256:
                    raise ValueError
            except (OSError, ValueError) as exc:
                raise HTTPException(409, f"图片文件缺失或校验失败，请检查 {file.media_key(size)}") from exc
    occupied = db.scalar(select(Item.id).where(Item.id.not_in(ids),
                         Item.sha256.in_([p["media"]["sha256"] for p in pictures])))
    if occupied is not None:
        raise HTTPException(409, f"原图已被档案 #{occupied} 占用，请先检查图库")


def votes(db: Session, item: Item) -> Votes:
    found = {uid: at for uid, at in db.execute(select(UserLike.user_id, UserLike.created_at)
                                              .where(UserLike.meme_id == item.id))}
    if item.likes != item.legacy_likes + len(found):
        raise HTTPException(409, f"#{item.id} 的点赞总数与记录不一致，请先核对")
    return found


def combine(a: Votes, b: Votes) -> Votes:
    return {user: max(group[user] for group in (a, b) if user in group) for user in a.keys() | b.keys()}


def split(db: Session, merge_id: int, current: Votes) -> tuple[Votes, Votes]:
    # A new or re-created vote has no provenance. It stays on the target.
    target, source = current.copy(), {}
    for origin in db.scalars(select(MergeLike).where(MergeLike.merge_id == merge_id)):
        uid = origin.user_id
        if uid not in current:
            continue
        if origin.target_at is None:
            target.pop(uid)
        else:
            target[uid] = origin.target_at
        if origin.source_at is not None:
            source[uid] = origin.source_at
    return target, source


def remember(db: Session, merge_id: int, a: Votes, b: Votes) -> None:
    db.add_all(MergeLike(merge_id=merge_id, user_id=uid, target_at=a.get(uid), source_at=b.get(uid))
               for uid in a.keys() | b.keys())


def apply_pair(db: Session, target: Item, source: Item, a: dict, b: dict,
               target_votes: Votes, source_votes: Votes, *, undo: bool) -> None:
    ids = [target.id, source.id]
    # A swap crosses an immediate UNIQUE constraint. No other transaction sees this placeholder.
    if state(target)["media"] != a["media"] or state(source)["media"] != b["media"]:
        target.sha256 = uuid4().hex * 2
        db.flush()
        for item, picture in ((source, b), (target, a)):
            media = picture["media"]
            for key in MEDIA_FIELDS:
                setattr(item, key, media[key])
            item.media_owner_id = media["owner"] if media["owner"] != item.id else None
            db.flush()
    target.name = a["name"]
    set_labels(db, target, a["tag"], a["series"])
    source.merged_into_id = None if undo else target.id
    db.execute(delete(UserLike).where(UserLike.meme_id.in_(ids)))
    for item, picture, links in ((target, a, target_votes), (source, b, source_votes)):
        item.legacy_likes = picture["legacy_likes"]
        item.likes = item.legacy_likes + len(links)
        db.add_all(UserLike(meme_id=item.id, user_id=user, created_at=at) for user, at in links.items())
    db.execute(delete(SimilarMeme).where(or_(SimilarMeme.meme_id.in_(ids), SimilarMeme.similar_id.in_(ids))))
    for pair in db.scalars(select(DuplicateCandidate).where(DuplicateCandidate.active, or_(
            DuplicateCandidate.a_id.in_(ids), DuplicateCandidate.b_id.in_(ids)))):
        pair.active = False
        pair.revision = uuid4().hex
