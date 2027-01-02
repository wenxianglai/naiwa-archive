"""Read-only inventory of PostgreSQL media, including offline images and disabled avatars."""
import argparse
from dataclasses import asdict, dataclass, field
import hashlib
import json
from pathlib import Path
import re
import stat
import sys

from PIL import Image
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, load_only, raiseload

from admin.merge_state import reserved_files
from app.database import begin_request, check_schema, database, storage_root
from app.models import ArchiveItem, Avatar, RestoreSource
from app.services.gif import decode_gif, preview_dimensions, read_media, validate_cover
from app.services.ingest import PREVIEW_SIZES, decode
from scripts.backup import is_plain_directory
from scripts.verification import AVATAR_REVISIONS, GIF_REVISIONS


@dataclass
class Finding:
    code: str
    path: str
    detail: str


@dataclass
class Report:
    originals: int = 0
    previews: int = 0
    avatars: int = 0
    history: int = 0
    errors: list[Finding] = field(default_factory=list)
    warnings: list[Finding] = field(default_factory=list)


def inspect_image(root: Path, key: str, kind: str, report: Report, item: ArchiveItem | None = None) -> None:
    path = root / key
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            report.errors.append(Finding("unsafe_path", key, "不是普通文件，未读取"))
            return
        with path.open("rb") as stream:
            raw = read_media(stream, gif=item is not None and item.extension == "gif")
    except ValueError as exc:
        report.errors.append(Finding("corrupt_" + kind, key, str(exc)))
        return
    except FileNotFoundError:
        report.errors.append(Finding("missing_" + kind, key, "找不到文件"))
        return
    except OSError as exc:
        report.errors.append(Finding("read_error", key, str(exc)))
        return

    if kind == "original" and item:
        if hashlib.sha256(raw).hexdigest() != item.sha256:
            report.errors.append(Finding("hash_mismatch", key, "SHA-256 与数据库不一致"))
        if len(raw) != item.file_size:
            report.errors.append(Finding("size_mismatch", key, f"预期 {item.file_size} 字节，实际 {len(raw)}"))
    try:
        if kind == "preview" and item and item.extension == "gif":
            validate_cover(raw, item.width, item.height, int(key.split("/")[0]))
            return
        if kind == "original" and item and item.extension == "gif":
            decoded = decode_gif(raw)
            ext, image = decoded.extension, decoded.image
            if (decoded.frame_count, decoded.duration_ms) != (item.frame_count, item.duration_ms):
                report.errors.append(Finding("animation_mismatch", key, "帧数或单轮时长与数据库不一致"))
        else:
            # All covers (and all avatars) must be static, even for tiny GIFs.
            ext, image = decode(raw)
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        report.errors.append(Finding("corrupt_" + kind, key, f"解码失败 ({type(exc).__name__})"))
        return
    with image:
        width, height = image.size
    if ext != (key.rsplit(".", 1)[-1] if item else "png"):
        report.errors.append(Finding("format_mismatch", key, f"实际格式为 {ext}"))
    if kind == "preview" and item:
        limit = int(key.split("/")[0])
        dimensions = preview_dimensions(item.width, item.height, limit)
    else:
        dimensions = (item.width, item.height) if item else (256, 256)
    if (width, height) != dimensions:
        expected = f"{dimensions[0]}×{dimensions[1]}"
        report.errors.append(Finding("dimensions_mismatch", key, f"预期 {expected}，实际 {width}×{height}"))


def verify_gif(path: Path) -> None:
    """Check an original without a live ORM record, e.g. a previous version or Inbox copy."""
    with path.open("rb") as stream:
        decoded = decode_gif(read_media(stream, gif=True))
    decoded.image.close()


def scan(root: Path, engine: Engine, *, restore_revision: str | None = None) -> Report:
    if not is_plain_directory(root):
        raise ValueError(f"图库目录不可用：{root}")
    check_schema(engine, restore_revision=restore_revision)
    custom_avatars = restore_revision in AVATAR_REVISIONS
    with Session(engine) as db:
        begin_request(db, write=False)
        if engine.dialect.name == "postgresql":
            db.connection().exec_driver_sql("SET TRANSACTION READ ONLY")
        # Old snapshots are verified without migrating their schema or querying new columns.
        gifs = restore_revision is None or restore_revision in GIF_REVISIONS
        facts = (ArchiveItem.frame_count, ArchiveItem.duration_ms) if gifs else ()
        media_fields = load_only(
            ArchiveItem.id, ArchiveItem.width, ArchiveItem.height, ArchiveItem.extension,
            ArchiveItem.file_size, ArchiveItem.sha256, ArchiveItem.media_owner_id, ArchiveItem.media_version, *facts,
        )
        items = db.scalars(select(ArchiveItem).options(media_fields, raiseload("*")).order_by(ArchiveItem.id)).all()
        avatars = db.scalars(select(Avatar).order_by(Avatar.id)).all()
        custom = db.connection().exec_driver_sql(
            "SELECT id, custom_avatar FROM public.users WHERE custom_avatar IS NOT NULL"
        ).all() if custom_avatars else []
        sources = dict(db.execute(select(RestoreSource.sha256, RestoreSource.meme_id)).tuples().all())
        reserved = reserved_files(db)

    report = Report(originals=len(items), avatars=len(avatars) + len(custom))
    expected: set[str] = set()
    # Merges can swap the physical files without renaming their historical versions.
    owners = {item.media_owner_id or item.id for item in items}
    replaced = {item.media_owner_id or item.id for item in items if item.media_version}
    replaced.update({item.id for item in items} - owners)
    replaced.update(sources.values())
    folders = ("original", *PREVIEW_SIZES, "avatars")
    blocked = set()
    for folder in (*folders, "user_avatars") if custom_avatars else folders:
        directory = root / folder
        if not is_plain_directory(directory, missing_ok=True):
            blocked.add(folder)
            report.errors.append(Finding("unsafe_path", folder, "目录异常、符号链接或目录联接，已跳过"))

    def check(key: str, kind: str, item: ArchiveItem | None = None) -> None:
        folder, name = key.split("/", 1)
        if not name or name in (".", "..") or any(char in name for char in "/\\:\0"):
            report.errors.append(Finding("unsafe_path", key, "数据库中的文件名无效"))
            return
        expected.add(key)
        if folder not in blocked:
            inspect_image(root, key, kind, report, item)

    def check_media(item: ArchiveItem, *, historical: bool) -> None:
        original = item.media_key("original")
        check(original, "original", item)
        if sources.get(item.sha256) == (item.media_owner_id or item.id):
            del sources[item.sha256]
        if historical:
            report.history += 1
        for size in PREVIEW_SIZES:
            key = item.media_key(size)
            if key != original:
                if historical:
                    report.history += 1
                else:
                    report.previews += 1
                check(key, "preview", item)

    for item in items:
        check_media(item, historical=False)
    for item in reserved:
        if item.media_key("original") not in expected:
            check_media(item, historical=True)
    for avatar in avatars:
        check("avatars/" + avatar.filename, "avatar")
    for user_id, version in custom:
        if not re.fullmatch(r"[0-9a-f]{32}", version):
            report.errors.append(Finding("invalid_avatar_version", "user_avatars", "个人头像版本无效"))
        else:
            check(f"user_avatars/{user_id}-{version}.png", "avatar")

    for folder in folders:
        directory = root / folder
        if folder in blocked or not directory.exists():
            continue
        for path in sorted(directory.iterdir()):
            key = path.relative_to(root).as_posix()
            if key in expected:
                continue
            if not stat.S_ISREG(path.lstat().st_mode):
                report.errors.append(Finding("unsafe_path", key, "目录项异常，已跳过"))
                continue
            if path.name in (".DS_Store", ".gitkeep"):
                continue
            match = re.fullmatch(r"([0-9]+)(?:-[0-9a-f]{32})?\.(?:jpg|png|gif)", path.name)
            if folder != "avatars" and match and int(match[1]) in replaced and (gifs or path.suffix != ".gif"):
                if path.suffix == ".gif":
                    if folder != "original":
                        report.errors.append(Finding("unexpected_gif", key, "预览目录不应有 GIF"))
                        continue
                    try:
                        verify_gif(path)
                    except (OSError, ValueError) as exc:
                        report.errors.append(Finding("corrupt_history", key, str(exc)))
                report.history += 1
                if folder == "original" and sources:
                    with path.open("rb") as stream:
                        digest = hashlib.file_digest(stream, "sha256").hexdigest()
                    if sources.get(digest) == int(match[1]):
                        del sources[digest]
                continue
            report.warnings.append(Finding("unexpected_file", key, "无当前记录引用，请人工核对"))
    for digest, item_id in sorted(sources.items()):
        report.errors.append(Finding("missing_restore_source", f"original/{item_id}", f"未找到修复来源 {digest}"))
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="只读检查原图、预览、头像和历史文件")
    parser.add_argument("--json", action="store_true", help="输出 JSON 报告")
    args = parser.parse_args()
    engine = database()
    try:
        root = storage_root()
        report = scan(root, engine)
        if args.json:
            print(json.dumps({"storage": str(root), **asdict(report)}, ensure_ascii=False))
        else:
            print(f"图库 {root}\n原图 {report.originals}（含已下架），独立预览 {report.previews}，"
                  f"头像 {report.avatars}，可能的历史文件 {report.history}")
            for issue in report.errors + report.warnings:
                print(f"[{issue.code}] {issue.path}  {issue.detail}")
            print(f"错误 {len(report.errors)}，提醒 {len(report.warnings)}。未修改文件或数据库。")
        return 1 if report.errors else 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, SQLAlchemyError) as exc:
        print(f"未完成：{exc}", file=sys.stderr)
        raise SystemExit(2)
