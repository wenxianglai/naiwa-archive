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
from sqlalchemy.orm import Session, raiseload

from app.database import begin_request, check_schema, database, storage_root
from app.models import ArchiveItem, Avatar, RestoreSource
from app.services.ingest import PREVIEW_SIZES, decode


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
        raw = path.read_bytes()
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
        ext, image = decode(raw)
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        report.errors.append(Finding("corrupt_" + kind, key, f"解码失败 ({type(exc).__name__})"))
        return
    with image:
        width, height = image.size
    if ext != (item.extension if item else "png"):
        report.errors.append(Finding("format_mismatch", key, f"实际格式为 {ext}"))
    if kind == "preview" and item:
        limit = int(key.split("/")[0])
        # Pillow rounds the short side to the nearest pixel, with a minimum of one.
        valid = max(width, height) == limit and abs(width * item.height - height * item.width) <= max(
            item.width, item.height)
        expected = f"长边 {limit}，比例 {item.width}:{item.height}"
    else:
        dimensions = (item.width, item.height) if item else (256, 256)
        valid = (width, height) == dimensions
        expected = f"{dimensions[0]}×{dimensions[1]}"
    if not valid:
        report.errors.append(Finding("dimensions_mismatch", key, f"预期 {expected}，实际 {width}×{height}"))


def scan(root: Path, engine: Engine) -> Report:
    if not root.is_dir() or root.is_symlink():
        raise ValueError(f"图库目录不可用：{root}")
    check_schema(engine)
    with Session(engine) as db:
        begin_request(db, write=False)
        if engine.dialect.name == "postgresql":
            db.connection().exec_driver_sql("SET TRANSACTION READ ONLY")
        items = db.scalars(select(ArchiveItem).options(raiseload("*")).order_by(ArchiveItem.id)).all()
        avatars = db.scalars(select(Avatar).order_by(Avatar.id)).all()
        sources = dict(db.execute(select(RestoreSource.sha256, RestoreSource.meme_id)).tuples().all())

    report = Report(originals=len(items), avatars=len(avatars))
    expected: set[str] = set()
    replaced = {item.id for item in items if item.media_version}
    folders = ("original", *PREVIEW_SIZES, "avatars")
    blocked = set()
    for folder in folders:
        directory = root / folder
        if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
            blocked.add(folder)
            report.errors.append(Finding("unsafe_path", folder, "目录异常或符号链接，已跳过"))

    def check(key: str, kind: str, item: ArchiveItem | None = None) -> None:
        folder, name = key.split("/", 1)
        if not name or name in (".", "..") or any(char in name for char in "/\\:\0"):
            report.errors.append(Finding("unsafe_path", key, "数据库中的文件名无效"))
            return
        expected.add(key)
        if folder not in blocked:
            inspect_image(root, key, kind, report, item)

    for item in items:
        original = item.media_key("original")
        check(original, "original", item)
        for size in PREVIEW_SIZES:
            key = item.media_key(size)
            if key != original:
                report.previews += 1
                check(key, "preview", item)
    for avatar in avatars:
        check("avatars/" + avatar.filename, "avatar")

    # A replacement keeps its old original and previews. Only Restore records the old digest.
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
            match = re.fullmatch(r"([0-9]+)(?:-[0-9a-f]{32})?\.(?:jpg|png)", path.name)
            if folder != "avatars" and match and int(match[1]) in replaced:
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
