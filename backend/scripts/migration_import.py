"""Validate C1 packages and rehearse imports in a dedicated local PostgreSQL cluster."""
import argparse
from collections import Counter
from contextlib import contextmanager, nullcontext
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from tempfile import mkdtemp
from uuid import uuid4
from typing import BinaryIO, Iterator
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import URL, create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from admin import inbox
from app.database import PROJECT, setting, storage_root
from app.models import ArchiveItem, Series, Tag
from app.services.ingest import Metadata, ingest
from scripts import migration
from scripts.backup import project_path
from scripts.backup_bundle import Source, check_root, checksum, destination
from scripts.inbox_files import review_lock
from scripts.migration_preview import Catalog, DefaultName, Picture
from scripts.migration_validation import REVISION, encode, image_bytes, manifest_for, validate


@dataclass
class Decision:
    sourceId: int | None
    sha256: str
    status: str
    targetId: int | None = None
    differences: list[str] = field(default_factory=list)


def existing(item: Picture, row: ArchiveItem, original: Path) -> Decision:
    decision = Decision(item.id, item.sha256, "duplicate", row.id)
    if row.merged_into_id:
        decision.status = "merged"
    elif row.review_pending:
        decision.status = "review_pending"
    elif row.deleted_at:
        decision.status = "deleted"
    elif not original.exists() or checksum_checked(original) != item.sha256:
        decision.status = "damaged"
    elif item.metadata:
        meta = item.metadata
        if meta.name != row.name:
            decision.differences.append("name")
        if set(meta.tag) != set(row.tag):
            decision.differences.append("tag")
        if meta.series != row.series:
            decision.differences.append("series")
        if decision.differences:
            decision.status = "conflict"
    return decision


def checksum_checked(path: Path) -> str:
    before = Source.read(path)
    digest = checksum(path)
    if Source.read(path) != before:
        raise ValueError("校验期间文件发生变化")
    return digest


@dataclass
class TargetMedia:
    current: dict[str, tuple[ArchiveItem, Path]] = field(default_factory=dict)
    history: set[str] = field(default_factory=set)
    incomplete_ids: list[int] = field(default_factory=list)


def target_media(root: Path, rows: list[ArchiveItem], known: dict[int, set[str]]) -> TargetMedia:
    # Ordinary replacements keep the old original on disk without a RestoreSource row.
    media = TargetMedia()
    for row, path, previous, incomplete in migration.originals(root, rows, known):
        media.current[row.sha256] = (row, path)
        media.history.update(previous)
        if incomplete:
            media.incomplete_ids.append(row.id)
    return media


def plan(catalog: Catalog, target: Path, engine: Engine) -> tuple[list[Decision], list[str], list[str], list[int]]:
    with Session(engine) as db:
        rows, known = migration.library_rows(db)
        if db.connection().exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() != REVISION:
            raise ValueError(f"目标 Database 需要 {REVISION}")
        tags = set(db.scalars(select(Tag.name)))
        series = set(db.scalars(select(Series.name)))

    media = target_media(target / "media", rows, known)
    queue = target / "inbox"
    pending = {}
    if queue.exists():
        pending = {digest: waiting for digest, _, waiting in migration.queue_files(queue, set(), include_rejected=True)}
    source_history = {digest for item in catalog.items for digest in item.previous}
    decisions = []
    new_tags: set[str] = set()
    new_series: set[str] = set()
    for item in catalog.items:
        key = item.sha256
        if key in media.current:
            decisions.append(existing(item, *media.current[key]))
            continue
        if key in media.history:
            status = "history"
        elif key in pending:
            status = "waiting" if pending[key] else "rejected"
        elif item.previous or item.media_owner or item.incomplete_history or key in source_history:
            status = "source_history"
        elif media.incomplete_ids:
            status = "incomplete_history"
        elif item.id is None:
            status = "queue"
        else:
            status = "publish"
            assert item.metadata is not None
            new_tags.update(item.metadata.tag)
            if item.metadata.series:
                new_series.add(item.metadata.series)
        decisions.append(Decision(item.id, key, status))
    return decisions, sorted(new_tags - tags), sorted(new_series - series), media.incomplete_ids


def write_record(stream: BinaryIO, record: dict) -> None:
    stream.write(encode(record) + b"\n")
    stream.flush()
    os.fsync(stream.fileno())


def save(path: Path, record: dict) -> None:
    staged = path.with_name(f".partial-{uuid4().hex}")
    try:
        with staged.open("xb") as stream:
            write_record(stream, record)
        os.link(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def drafts_for(catalog: Catalog, queued: set[str]) -> dict | None:
    drafts = []
    for item in catalog.items:
        if item.sha256 in queued and item.metadata:
            draft = {"digest": item.sha256, **item.metadata.model_dump()}
            if isinstance(item.metadata.name, DefaultName):
                del draft["name"]
            drafts.append(draft)
    if not drafts:
        return None
    return dict(format="naiwa.drafts", version=1, exportedAt=catalog.exported_at, records=drafts)


def apply_items(archive: ZipFile, catalog: Catalog, decisions: list[Decision], target: Path,
                engine: Engine, folder: Path) -> dict:
    # Persist matching drafts before publishing any Inbox file, including on interrupted runs.
    drafts = drafts_for(catalog, {d.sha256 for d in decisions if d.status == "queue"})
    if drafts:
        save(folder / "drafts.json", drafts)

    queued = {}
    with (folder / "progress.jsonl").open("xb") as journal:
        for item, decision in zip(catalog.items, decisions, strict=True):
            if decision.status not in ("publish", "queue"):
                continue
            raw, ext = image_bytes(archive, item)
            write_record(journal, {**asdict(decision), "status": "applying"})
            if decision.status == "publish":
                assert item.metadata is not None
                result = ingest(raw, Metadata.model_validate(item.metadata.model_dump()), target / "media", engine)
                decision.status = result.status
                decision.targetId = result.id
            else:
                added = inbox._write(raw, target / "inbox" / f"{item.sha256}.{ext}", item.sha256)
                stat = added.path.stat()
                queued[item.sha256] = [added.path.name, stat.st_dev, stat.st_ino, stat.st_mtime_ns]
                decision.status = "queued"
            write_record(journal, asdict(decision))
    return queued


def utc(value: datetime) -> datetime:
    """PostgreSQL uses the session zone. SQLite fixtures return naive UTC."""
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def record_batch(engine: Engine, folder: Path, decisions: list[Decision], queued: dict) -> None:
    """Keep local ownership evidence separate from the portable report."""
    ids = [d.targetId for d in decisions if d.status == "imported"]
    published = {}
    with Session(engine) as db:
        for start in range(0, len(ids), 500):
            stmt = select(ArchiveItem).where(ArchiveItem.id.in_(ids[start:start + 500]))
            for row in db.scalars(stmt):
                published[row.sha256] = [row.id, utc(row.created_at).isoformat(), utc(row.updated_at).isoformat(),
                                         row.media_version]
    files = {p.name: checksum_checked(p) for p in folder.iterdir() if p.suffix in (".json", ".jsonl")}
    receipts = folder.parents[1] / ".migration-receipts"
    receipts.mkdir(mode=0o700, exist_ok=True)
    check_root(receipts)
    save(receipts / (folder.name + ".json"), dict(files=files, published=published, queued=queued))


def run(path: Path, target: Path | None = None, engine: Engine | None = None, *, confirm: str | None = None) -> dict:
    check_root(path, directory=False)
    before = Source.read(path)
    digest = checksum_checked(path)
    if confirm is not None and confirm != digest:
        raise ValueError("--confirm 需要本次 ZIP 的完整 SHA-256")
    with ZipFile(path) as archive:
        catalog = validate(archive)
        if Source.read(path) != before:
            raise ValueError("迁移包已改变")
        if target is None and engine is None and confirm is None:
            return {**manifest_for(catalog, REVISION), "packageSha256": digest}
        if target is None or engine is None:
            raise ValueError("缺少隔离目标")
        check_root(target)
        queue = target / "inbox"
        for directory in (queue, target / "reports", target / "media", target / "media/320",
                          target / "media/640", target / "media/original"):
            if os.path.lexists(directory):
                check_root(directory)
        if confirm:
            queue.mkdir(mode=0o700, exist_ok=True)
        with review_lock(queue) if confirm else nullcontext():
            decisions, tags, series, incomplete = plan(catalog, target, engine)
            if confirm and any(d.status == "incomplete_history" for d in decisions):
                raise ValueError(f"目标图库历史不完整，请检查以下 ID 的原图并重新预览：{incomplete}")
            report = dict(source=catalog.source, packageSha256=digest, newTags=tags, newSeries=series,
                          incompleteHistoryIds=incomplete,
                          startedAt=datetime.now(timezone.utc).isoformat(), mode="apply" if confirm else "dry-run")

            def snapshot() -> dict:
                return {**report, "items": [asdict(d) for d in decisions],
                        "counts": dict(Counter(d.status for d in decisions))}

            if not confirm:
                return snapshot()
            reports = target / "reports"
            reports.mkdir(mode=0o700, exist_ok=True)
            folder = Path(mkdtemp(dir=reports, prefix=digest[:12] + "-"))
            report["reportDirectory"] = str(folder)
            save(folder / "plan.json", snapshot())
            queued = apply_items(archive, catalog, decisions, target, engine, folder)
            result = snapshot()
            save(folder / "result.json", result)
            record_batch(engine, folder, decisions, queued)
            return result


@contextmanager
def sandbox(target: Path) -> Iterator[Engine]:
    """Use only a private local Unix socket and its paired cluster. No application DSN."""
    if setting("NAIWA_PRODUCTION") == "1" or any(os.getenv(k) for k in ("PGHOSTADDR", "PGSERVICE")):
        raise ValueError("仅允许本地隔离环境，请勿设置 Production、PGHOSTADDR 或 PGSERVICE")
    check_root(target)
    destination(target, [storage_root(), PROJECT / "inbox"])
    check_root(target / "cluster")
    socket = target / ".s.PGSQL.55519"
    if (not target.is_absolute() or "," in str(target) or socket.is_symlink() or not socket.is_socket()
            or target.stat().st_mode & 0o077):
        raise ValueError("请指定权限为 700 的本地测试目录，并启动专用 PostgreSQL")
    url = URL.create("postgresql+psycopg", username="fixture", host=str(target), port=55519,
                     database="naiwa_migration_test")
    engine = create_engine(url, connect_args={"connect_timeout": 3, "options": "-csearch_path=public"})
    try:
        with engine.connect() as db:
            name, local, folder = db.exec_driver_sql(
                "SELECT current_database(), inet_server_addr() IS NULL AND current_setting('listen_addresses') = '', "
                "current_setting('data_directory')"
            ).one()
            if not local or name != url.database or Path(folder).resolve() != target / "cluster":
                raise ValueError("PostgreSQL 与指定的隔离目录不匹配")
        yield engine
    finally:
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验迁移包，或在独立的本机 PostgreSQL 上演练导入")
    parser.add_argument("mode", choices=("validate", "dry-run", "apply"))
    parser.add_argument("package", type=project_path)
    parser.add_argument("--sandbox", type=project_path, help="本机测试 Cluster 和图库所在的私有目录")
    parser.add_argument("--confirm", help="确认导入的 ZIP SHA-256，来自 Dry Run")
    args = parser.parse_args(argv)
    if (args.mode == "validate") != (args.sandbox is None) or (args.mode == "apply") != (args.confirm is not None):
        parser.error("仅 dry-run 和 apply 需要 --sandbox，仅 apply 需要 --confirm SHA256")
    try:
        if args.sandbox is None:
            result = run(args.package)
        else:
            with sandbox(args.sandbox) as engine:
                result = run(args.package, args.sandbox, engine, confirm=args.confirm)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except ValidationError as exc:
        print(f"清单字段有误 {exc.errors(include_input=False)[0]['loc']}", file=sys.stderr)
    except SQLAlchemyError:
        print("隔离 PostgreSQL 连接或操作失败，请检查测试实例和 Revision。", file=sys.stderr)
    except (OSError, ValueError, BadZipFile, RecursionError, NotImplementedError, HTTPException) as exc:
        print(f"迁移演练失败，{exc}", file=sys.stderr)
    except KeyboardInterrupt:
        print("演练已中断，可重新执行 Dry Run 检查进度。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
