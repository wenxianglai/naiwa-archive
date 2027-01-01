"""Export shareable catalogs and compare them locally without applying changes."""
import argparse
from collections import defaultdict
from collections.abc import Iterator
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, defer

from admin import inbox
from admin.merge_state import reserved_files
from app.database import PROJECT, begin_request, database, storage_root
from app.models import ArchiveItem, RestoreSource
from scripts.backup import project_path
from scripts.backup_bundle import Draft, Source, check_root, checksum, read_drafts
from scripts.migration_preview import LABELS, Annotation, Catalog, DefaultName, Issue, Picture, SourceName, compare

OUTPUT = PROJECT / "storage/migrations"
LIMIT = 64 * 1024 * 1024
ORIGINAL = re.compile(r"([0-9]+)(?:-[0-9a-f]{32})?\.(?:jpg|png)")


def read_file(path: Path) -> bytes:
    before = Source.read(path)
    raw = path.read_bytes()
    if before != Source.read(path):
        raise ValueError("导出期间文件发生变化，请暂停写入后重试")
    return raw


def library_rows(db: Session) -> tuple[list[ArchiveItem], dict[int, set[str]]]:
    """Load the library and reserved digests in the caller's read snapshot."""
    begin_request(db, write=False)
    if db.get_bind().dialect.name == "postgresql":
        db.connection().exec_driver_sql("SET TRANSACTION READ ONLY")
    return snapshot_rows(db)


def snapshot_rows(db: Session) -> tuple[list[ArchiveItem], dict[int, set[str]]]:
    """Use a read-only snapshot already opened by the caller."""
    rows = db.scalars(select(ArchiveItem).options(
        defer(ArchiveItem.likes), defer(ArchiveItem.legacy_likes)
    ).order_by(ArchiveItem.id)).all()
    known: dict[int, set[str]] = defaultdict(set)
    for digest, owner in db.execute(select(RestoreSource.sha256, RestoreSource.meme_id)):
        known[owner].add(digest)
    for item in reserved_files(db):
        known[item.id].add(item.sha256)
    return list(rows), known


def originals(root: Path, rows: list[ArchiveItem], known: dict[int, set[str]]) -> Iterator[
    tuple[ArchiveItem, Path, list[str], bool]
]:
    if any(r.extension == "gif" for r in rows):
        raise ValueError("旧迁移工具不支持包含 GIF 的图库，请使用完整备份")
    current = {r.media_key("original") for r in rows}
    live: dict[int, set[str]] = defaultdict(set)
    unversioned: set[int] = set()
    for row in rows:
        owner = row.media_owner_id or row.id
        live[owner].add(row.sha256)
        if not row.media_version:
            unversioned.add(owner)
    changed = {r.media_owner_id or r.id for r in rows if r.media_version}
    changed.update({r.id for r in rows} - live.keys())
    previous: dict[int, set[str]] = defaultdict(set)
    folder = root / "original"
    if os.path.lexists(root):
        check_root(root)
    if os.path.lexists(folder):
        check_root(folder)
        for path in folder.iterdir():
            if path.suffix.lower() == ".gif":
                raise ValueError("旧迁移工具不支持 GIF 历史原件，请使用完整备份")
            match = ORIGINAL.fullmatch(path.name)
            if not match or "original/" + path.name in current:
                continue
            owner = int(match[1])
            if owner in changed or owner in known:
                Source.read(path)
                previous[owner].add(checksum(path))

    for r in rows:
        key = r.media_key("original")
        if not ORIGINAL.fullmatch(key.removeprefix("original/")):
            raise ValueError(f"图片 #{r.id} 的媒体引用异常")
        expected = known[r.id] - live[r.id]
        history = (previous[r.id] | known[r.id]) - live[r.id]
        incomplete = bool(expected - previous[r.id] or (r.id not in unversioned and not history))
        yield r, root / key, sorted(history), incomplete


def library(engine: Engine, root: Path) -> list[Picture]:
    with Session(engine) as db:
        rows, known = library_rows(db)
    result = []
    for r, path, history, incomplete in originals(root, rows, known):
        signal = None
        issue: Issue | None = None
        try:
            raw = read_file(path)
        except FileNotFoundError:
            issue = "missing"
        else:
            if sha256(raw).hexdigest() != r.sha256:
                issue = "checksum_mismatch"
            else:
                signal, _, _ = inbox.inspect_picture(raw)
                if signal is None:
                    issue = "invalid"
        result.append(Picture(
            id=r.id, sha256=r.sha256,
            state="merged" if r.merged_into_id else "deleted" if r.deleted_at else "published",
            metadata=Annotation(name=r.name, tag=r.tag, series=r.series),
            width=r.width, height=r.height, dhash=f"{signal:016x}" if signal is not None else None,
            issue=issue, merged_into=r.merged_into_id, media_owner=r.media_owner_id,
            previous=history, incomplete_history=incomplete,
        ))
    return result


def queue_files(folder: Path, seen: set[str], *, include_rejected: bool) -> Iterator[tuple[str, bytes, bool]]:
    check_root(folder)
    if include_rejected and os.path.lexists(folder / inbox.REJECTED):
        check_root(folder / inbox.REJECTED)
    directories = [folder]
    if include_rejected:
        directories.extend(folder / inbox.REJECTED / reason for reason in inbox.REASONS)
    for directory in directories:
        if not os.path.lexists(directory):
            continue
        check_root(directory)
        for path in sorted(directory.iterdir()):
            if path.name.startswith("."):
                continue
            if path.suffix.lower() == ".gif":
                raise ValueError("旧迁移工具不支持待审 GIF，请使用完整备份")
            if path.suffix.lower() not in inbox.PICTURE_SUFFIXES:
                continue
            raw = read_file(path)
            digest = sha256(raw).hexdigest()
            if digest in seen:
                continue
            seen.add(digest)
            yield digest, raw, directory == folder


def draft_metadata(draft: Draft | None) -> Annotation | None:
    if not draft:
        return None
    name = draft.name if "name" in draft.model_fields_set else DefaultName(mode="default")
    return Annotation(name=name, tag=draft.tag, series=draft.series)


def add_queue(items: list[Picture], folder: Path, drafts: dict[str, Draft]) -> None:
    # Match Local Admin precedence: accepted (including previous versions), waiting, rejected.
    seen = {digest for item in items for digest in (item.sha256, *item.previous)}
    for digest, raw, waiting in queue_files(folder, seen, include_rejected=True):
        signal, width, height = inbox.inspect_picture(raw)
        metadata = draft_metadata(drafts.get(digest)) if waiting else None
        items.append(Picture(
            id=None, sha256=digest, state="waiting" if waiting else "rejected",
            metadata=metadata, width=width, height=height,
            dhash=f"{signal:016x}" if signal is not None else None,
            issue="invalid" if signal is None else None,
        ))


def export(engine: Engine, root: Path, source: str, queue: Path | None = None,
           drafts: Path | None = None) -> Catalog:
    if drafts and not queue:
        raise ValueError("--drafts 需要同时指定 --include-inbox")
    items = library(engine, root)
    if queue:
        records: dict[str, Draft] = {}
        if drafts:
            check_root(drafts, directory=False)
            _, records = read_drafts(drafts)
        add_queue(items, queue, records)
    return Catalog(format="naiwa.catalog", version=1, source=source, includes_inbox=queue is not None,
                   includes_drafts=drafts is not None, exported_at=datetime.now(timezone.utc).isoformat(),
                   items=items)


def unique_fields(pairs: list[tuple[str, object]]) -> dict:
    fields: dict[str, object] = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError("清单含有重复字段")
        fields[key] = value
    return fields


def load(path: Path) -> Catalog:
    check_root(path, directory=False)
    if path.stat().st_size > LIMIT:
        raise ValueError("清单超过 64 MiB")
    data = json.loads(read_file(path).decode("utf-8-sig"), object_pairs_hook=unique_fields)
    return Catalog.model_validate(data)


def save(prefix: str, content: dict) -> Path:
    data = json.dumps(content, ensure_ascii=False, indent=2).encode("utf-8")
    if content["format"] == "naiwa.catalog" and len(data) > LIMIT:
        raise ValueError("清单超过 64 MiB")
    parent = OUTPUT
    while not os.path.lexists(parent):
        parent = parent.parent
    check_root(parent)
    OUTPUT.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = OUTPUT / f"{prefix}-{datetime.now():%Y%m%d-%H%M%S-%f}.json"
    temp = NamedTemporaryFile(dir=OUTPUT, delete=False)
    staged = Path(temp.name)
    try:
        with temp:
            temp.write(data)
        os.link(staged, target)
    finally:
        staged.unlink(missing_ok=True)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description="本地图库迁移预览，只输出 JSON")
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser("export")
    create.add_argument("--source", required=True, help="固定图库代号，小写字母开头，最多 40 位")
    create.add_argument("--include-inbox", action="store_true", help="含待审、退回图片的摘要")
    create.add_argument("--drafts", type=project_path, help="可选的审核草稿 JSON")
    preview = sub.add_parser("preview")
    preview.add_argument("base", type=project_path, help="基准库 A 的清单")
    preview.add_argument("incoming", type=project_path, help="待比较库 B 的清单")
    args = parser.parse_args()
    try:
        if args.action == "export":
            source = TypeAdapter(SourceName).validate_python(args.source)
            root = storage_root()
            if OUTPUT.is_relative_to(root) or root.is_relative_to(OUTPUT):
                raise ValueError("请让 storage/migrations 和 NAIWA_STORAGE 使用独立目录")
            engine = database()
            try:
                catalog = export(engine, root, source, PROJECT / "inbox" if args.include_inbox else None,
                                 args.drafts)
            finally:
                engine.dispose()
            path = save(f"naiwa-catalog-{source}", catalog.model_dump())
            print(f"{source} · 共 {len(catalog.items)} 条，原图异常 {sum(bool(p.issue) for p in catalog.items)} 条")
            print("清单包含标注和历史摘要，分享前请检查内容。")
        else:
            base, incoming = load(args.base), load(args.incoming)
            report = compare(base, incoming)
            path = save("naiwa-preview", report)
            print(f"仅预览 {incoming.source} v{incoming.version}（{len(incoming.items)} 条）"
                  f" → {base.source} v{base.version}（{len(base.items)} 条）")
            print("以下按待比较库计数，同一条记录可命中多项")
            for key, label in LABELS.items():
                print(f"{label}  {report['counts'][key]}")
            print(f"基准库原图或历史异常  {len(report['base_issues'])} 条")
            if base.includes_inbox != incoming.includes_inbox or base.includes_drafts != incoming.includes_drafts:
                print("两份清单的 Inbox 或草稿范围不同，请确认后再判断新增候选。")
            print("没有分配 ID 或写入图库。实际迁移前须重新验证两库。")
        print(path)
        return 0
    except ValidationError as exc:
        print(f"来源代号、标注或清单格式错误，请检查字段 {exc.errors(include_input=False)[0]['loc']}", file=sys.stderr)
    except SQLAlchemyError:
        print("无法读取图库，请检查 PostgreSQL 连接和数据库版本。", file=sys.stderr)
    except (OSError, ValueError, RecursionError) as exc:
        print(f"操作失败，{exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
