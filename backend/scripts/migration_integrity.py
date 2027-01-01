"""Read-only checks for a published image owned by an import batch."""
from pathlib import Path

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from app.models import (
    ArchiveItem, Comment, MemeMerge, Notification, RestoreSource, Submission, UserLike, VisitorLike,
)
from app.services.ingest import prepare
from scripts.backup_bundle import check_root
from scripts.migration import ORIGINAL, read_file
from scripts.migration_preview import Picture


def inspect_imported(db: Session, media: Path, row: ArchiveItem, item: Picture,
                     raw: bytes, ext: str) -> list[str]:
    """Compare a locked or snapshotted row with its validated ZIP entry."""
    metadata = item.metadata
    assert metadata is not None
    key = row.id
    # A zero counter alone cannot rule out interaction or ownership by another workflow.
    likes, comments, submission, history = db.execute(select(
        or_(exists().where(UserLike.meme_id == key),
            select(VisitorLike.meme_id).where(VisitorLike.meme_id == key).exists(),
            exists().where(Notification.liked_meme_id == key)),
        exists().where(Comment.meme_id == key),
        exists().where(Submission.meme_id == key),
        or_(exists().where(RestoreSource.meme_id == key),
            exists().where(or_(MemeMerge.target_id == key, MemeMerge.source_id == key)),
            exists().where(or_(ArchiveItem.merged_into_id == key, ArchiveItem.media_owner_id == key))),
    )).one()
    changed = {
        "sha256": row.sha256 != item.sha256,
        "dimensions": (row.width, row.height) != (item.width, item.height),
        "format": row.extension != ext,
        "file_size": row.file_size != len(raw),
        "name": row.name != metadata.name,
        "tag": row.tag != metadata.tag,
        "series": row.series != metadata.series,
        "review_pending": row.review_pending,
        "contributor": row.contributor_id is not None,
        "likes": likes or row.likes != 0 or row.legacy_likes != 0,
        "comments": comments,
        "submission": submission,
        "history": history or row.merged_into_id is not None or row.media_owner_id is not None,
    }
    issues = [code for code, found in changed.items() if found]
    if not ORIGINAL.fullmatch(row.media_key("original").removeprefix("original/")):
        return [*issues, "media_key"]

    # Derive preview paths from the original dimensions, even if the stored dimensions drifted.
    expected, files = prepare(raw, item.sha256)
    expected.id = key
    expected.media_version = row.media_version
    for size, content in files.items():
        path = media / expected.media_key(size)
        try:
            check_root(path, directory=False)
            if path.stat().st_size == len(content) and read_file(path) == content:
                continue
        except (ValueError, OSError):
            pass
        issues.append("original" if size == "original" else f"preview_{size}")
    return issues
