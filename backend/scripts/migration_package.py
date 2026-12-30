"""Create a local transport ZIP. Never upload, allocate IDs or modify source data."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZipFile

from PIL import Image
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from admin.inbox import inspect_picture
from app.database import PROJECT, database, setting, storage_root
from app.models import ArchiveItem
from app.services.ingest import decode
from scripts import migration
from scripts.backup import project_path
from scripts.backup_bundle import Draft, check_root, destination, read_drafts
from scripts.migration_preview import Annotation, Catalog, Picture, SourceName


def parse_ids(value: str) -> set[int]:
    tokens = [part.strip() for part in value.split(",")]
    if not all(re.fullmatch(r"[1-9][0-9]{0,18}", token) for token in tokens):
        raise argparse.ArgumentTypeError("请用逗号分隔正整数 ID，例如 1,2,3")
    ids = {int(token) for token in tokens}
    if len(ids) != len(tokens):
        raise argparse.ArgumentTypeError("图片 ID 不能重复")
    return ids


def encode(data: dict) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def image_details(raw: bytes, label: str) -> tuple[str, int, int, str]:
    try:
        ext, image = decode(raw)
        with image:
            width, height = image.size
        signal, _, _ = inspect_picture(raw)
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError(f"{label} 无法解码，请检查静态 JPEG 或 PNG 原图") from exc
    if signal is None:
        raise ValueError(f"{label} 无法读取")
    return ext, width, height, f"{signal:016x}"


def manifest_for(catalog: Catalog, revision: str) -> dict:
    items = catalog.items
    published = sum(p.id is not None for p in items)
    return {
        "format": "naiwa.migration", "version": 1, "source": catalog.source, "schemaRevision": revision,
        "exportedAt": catalog.exported_at, "items": len(items), "published": published,
        "waiting": len(items) - published, "includesInbox": catalog.includes_inbox,
        "includesDrafts": catalog.includes_drafts,
        "draftsMatched": sum(p.id is None and p.metadata is not None for p in items),
        "withHistory": sum(bool(p.previous or p.media_owner or p.incomplete_history) for p in items),
        "incompleteHistory": sum(p.incomplete_history for p in items),
    }


def write_image(archive: ZipFile, sums: dict[str, str], raw: bytes, digest: str,
                metadata: Annotation | None, row: ArchiveItem | None = None,
                history: list[str] | None = None, incomplete: bool = False) -> Picture:
    label = f"图片 #{row.id}" if row else f"待审图片 {digest[:12]}"
    if row and (len(raw) != row.file_size or sha256(raw).hexdigest() != digest):
        raise ValueError(f"{label} 与数据库的原图大小或 SHA-256 不符")
    ext, width, height, dhash = image_details(raw, label)
    if row and (width, height, ext) != (row.width, row.height, row.extension):
        raise ValueError(f"{label} 与数据库的尺寸或格式不符")
    folder = "originals" if row else "inbox"
    name = f"{folder}/{digest}.{ext}"
    if name in sums:
        raise ValueError(f"{label} 的原图摘要重复")
    archive.writestr(name, raw)
    sums[name] = digest
    return Picture(id=row.id if row else None, sha256=digest, state="published" if row else "waiting",
                   metadata=metadata, width=width, height=height, dhash=dhash, issue=None,
                   media_owner=row.media_owner_id if row else None, previous=history or [],
                   incomplete_history=incomplete)


def verify_written(path: Path, expected: dict[str, str]) -> None:
    """Read our own staged file back before publishing it. Never extract members."""
    with ZipFile(path) as archive:
        if sorted(archive.namelist()) != sorted(expected):
            raise ValueError("迁移包文件列表不符")
        for name, digest in expected.items():
            with archive.open(name) as stream:
                check = sha256()
                while chunk := stream.read(1024 * 1024):
                    check.update(chunk)
            if check.hexdigest() != digest:
                raise ValueError(f"迁移包写入校验失败，文件 {name}")


def package(engine: Engine, root: Path, source: str, output: Path, *, ids: set[int] | None = None,
            queue: Path | None = None, drafts: Path | None = None, inbox_only: bool = False) -> tuple[Path, dict]:
    source = TypeAdapter(SourceName).validate_python(source)
    if (drafts or inbox_only) and not queue:
        raise ValueError("导出草稿或仅导出待审图片需要指定 Inbox")
    if ids is not None and queue:
        raise ValueError("--ids 仅用于已上架图片，请单独导出 Inbox")
    destination(output, [root, queue or PROJECT / "inbox"])
    records: dict[str, Draft] = {}
    if drafts:
        check_root(drafts, directory=False)
        _, records = read_drafts(drafts)
    with Session(engine) as db:
        rows, known = migration.library_rows(db)
        revision = db.connection().exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
        if not re.fullmatch(r"pg_[0-9]{4}", revision):
            raise ValueError("无法识别 Alembic Revision")
    if queue and rows and not (root / "original").is_dir():
        raise ValueError("找不到原图目录，无法核对待审图片的历史，请检查图库路径")
    merge_targets = {r.merged_into_id for r in rows if r.merged_into_id is not None}
    visible = {r.id for r in rows if r.deleted_at is None and r.merged_into_id is None and not r.review_pending}
    if ids is not None and ids - visible:
        raise ValueError(f"以下 ID 不存在或未上架：{sorted(ids - visible)}")
    selected = visible if ids is None else ids
    if inbox_only:
        selected = set()
    now = datetime.now(timezone.utc)
    target = output / f"naiwa-migration-{source}-{now:%Y%m%d-%H%M%S-%f}.zip"
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    check_root(output)
    sums: dict[str, str] = {}
    items: list[Picture] = []
    seen: set[str] = set()
    # Catalog comparison normalizes tags as a set. Preserve display order for import.
    tag_order: dict[str, list[str]] = {}
    temp = NamedTemporaryFile(dir=output, prefix=".incomplete-naiwa-migration-", delete=False)
    staged = Path(temp.name)
    try:
        with temp:
            with ZipFile(temp, "w") as archive:
                for row, path, history, incomplete in migration.originals(root, rows, known):
                    if queue and incomplete:
                        raise ValueError(f"图片 #{row.id} 的原图历史不完整，无法对待审图片去重")
                    seen.add(row.sha256)
                    seen.update(history)
                    if row.id not in selected:
                        continue
                    metadata = Annotation(name=row.name, tag=row.tag, series=row.series)
                    tag_order[row.sha256] = row.tag
                    items.append(write_image(archive, sums, migration.read_file(path), row.sha256, metadata,
                                             row, history, incomplete or row.id in merge_targets))
                if queue:
                    for digest, raw, _ in migration.queue_files(queue, seen, include_rejected=False):
                        draft = records.get(digest)
                        if draft:
                            tag_order[digest] = draft.tag
                        items.append(write_image(archive, sums, raw, digest, migration.draft_metadata(draft)))
                if not items:
                    raise ValueError("没有符合条件的图片")
                catalog = Catalog(format="naiwa.catalog", version=1, source=source, exported_at=now.isoformat(),
                                  includes_inbox=queue is not None, includes_drafts=drafts is not None, items=items)
                document = catalog.model_dump()
                for item in document["items"]:
                    if item["metadata"] is not None:
                        item["metadata"]["tag"] = tag_order[item["sha256"]]
                catalog_bytes = encode(document)
                if len(catalog_bytes) > migration.LIMIT:
                    raise ValueError("清单超过 64 MiB，请分批导出")
                manifest = manifest_for(catalog, revision)
                for key, data in (("catalog.json", catalog_bytes), ("manifest.json", encode(manifest))):
                    archive.writestr(key, data)
                    sums[key] = sha256(data).hexdigest()
                checksums = encode(sums)
                archive.writestr("checksums.json", checksums)
                sums["checksums.json"] = sha256(checksums).hexdigest()
            temp.flush()
            os.fsync(temp.fileno())
        verify_written(staged, sums)
        os.link(staged, target)
    finally:
        staged.unlink(missing_ok=True)
    return target, manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="只读导出本地迁移 ZIP，默认仅包含已上架图片")
    parser.add_argument("--source", default=setting("NAIWA_MIGRATION_SOURCE", "naiwa-local"), help="固定来源代号，默认 naiwa-local")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--ids", type=parse_ids, help="仅导出指定的已上架 ID，如 1,2,3")
    scope.add_argument("--include-inbox", action="store_true", help="同时包含待审图片")
    scope.add_argument("--inbox-only", action="store_true", help="只导出待审图片")
    parser.add_argument("--drafts", type=project_path, help="审核页导出的草稿 JSON")
    parser.add_argument("--output", type=project_path, default=migration.OUTPUT, help="迁移包输出目录")
    args = parser.parse_args(argv)
    queue = PROJECT / "inbox" if args.include_inbox or args.inbox_only else None
    if args.drafts and not queue:
        parser.error("--drafts 需要 --include-inbox 或 --inbox-only")
    try:
        engine = database()
        try:
            path, info = package(engine, storage_root(), args.source, args.output, ids=args.ids, queue=queue,
                                 drafts=args.drafts, inbox_only=args.inbox_only)
        finally:
            engine.dispose()
        print(f"{info['source']} · {info['schemaRevision']} · 已上架 {info['published']} · 待审 {info['waiting']}"
              f" · 匹配草稿 {info['draftsMatched']} · 关联历史 {info['withHistory']}（不完整 {info['incompleteHistory']}）")
        if info["waiting"] > info["draftsMatched"]:
            print("部分待审图片没有匹配草稿，标注保留为未知。")
        print(f"ZIP 逐项校验通过 · {path.stat().st_size / 1024**2:.2f} MiB · 仅本地保存，未上传")
        print(path)
        return 0
    except ValidationError as exc:
        print(f"请检查来源代号或字段 {exc.errors(include_input=False)[0]['loc']}", file=sys.stderr)
    except SQLAlchemyError:
        print("无法读取图库或版本，请检查本机 PostgreSQL 与 Migration。", file=sys.stderr)
    except (OSError, ValueError, RecursionError, BadZipFile) as exc:
        print(f"迁移包导出失败，{exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
