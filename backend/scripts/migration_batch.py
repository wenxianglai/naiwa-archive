"""Verify and reversibly withdraw a completed import in its own sandbox."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import mkdtemp
from zipfile import BadZipFile, ZipFile

from pydantic import ValidationError
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import begin_request
from app.models import ArchiveItem
from app.services.ingest import lock_writes
from scripts.backup import project_path
from scripts.backup_bundle import Source, check_root, copy_source
from scripts.inbox_files import review_lock
from scripts.migration import read_file, rows_in_transaction, unique_fields
from scripts.migration_import import TargetMedia, checksum_checked, drafts_for, sandbox, save, target_media, utc
from scripts.migration_integrity import inspect_imported
from scripts.migration_preview import Catalog, Picture
from scripts.migration_validation import REVISION, encode, image_bytes, validate

WITH_TARGET = {"imported", "duplicate", "conflict", "merged", "review_pending", "deleted", "damaged"}
WITHOUT_TARGET = {"queued", "waiting", "rejected", "history", "source_history"}


def document(path: Path) -> tuple[dict, str]:
    check_root(path, directory=False)
    raw = read_file(path)
    data = json.loads(raw.decode(), object_pairs_hook=unique_fields)
    if not isinstance(data, dict):
        raise ValueError("批次文件格式无效")
    return data, sha256(raw).hexdigest()


def check_legacy(folder: Path, report: dict, catalog: Catalog) -> None:
    """C2 has no ownership receipt. Reconcile the local records for read-only verification."""
    progress = folder / "progress.jsonl"
    if not progress.exists() or not (folder / "plan.json").exists():
        raise ValueError("旧批次缺少计划或进度记录，无法核验")
    plan, _ = document(folder / "plan.json")
    planned = plan.get("items")
    if (not isinstance(planned, list) or len(planned) != len(report["items"])
            or any(not isinstance(r, dict) or not isinstance(r.get("status"), str) for r in planned)
            or plan.get("counts") != dict(Counter(r["status"] for r in planned))
            or any(plan.get(k) != report.get(k) for k in ("source", "packageSha256", "mode", "reportDirectory",
                                                           "startedAt", "newTags", "newSeries"))):
        raise ValueError("旧批次计划与报告不匹配")
    check_root(progress, directory=False)
    with progress.open("rb") as journal:
        for original, final in zip(planned, report["items"], strict=True):
            status = final["status"]
            if original == final and status not in ("imported", "queued"):
                continue
            # A concurrent insert can turn a planned publish into a duplicate.
            action = "queue" if status == "queued" else "publish"
            if (status not in ("imported", "queued", "duplicate")
                    or (action == "publish" and final["sourceId"] is None)
                    or original != {**final, "status": action, "targetId": None}
                    or journal.readline() != encode({**original, "status": "applying"}) + b"\n"
                    or journal.readline() != encode(final) + b"\n"):
                raise ValueError("旧批次进度、计划与报告不匹配")
        if journal.read(1):
            raise ValueError("旧批次含多余进度记录")
    drafts = drafts_for(catalog, {r["sha256"] for r in report["items"] if r["status"] == "queued"})
    file = folder / "drafts.json"
    saved_drafts = document(file)[0] if os.path.lexists(file) else None
    if saved_drafts != drafts:
        raise ValueError("旧批次草稿与迁移包不匹配")


def check_report(path: Path, catalog: Catalog, digest: str, target: Path) -> tuple[dict, str, dict | None]:
    folder = path.parent
    if path.name != "result.json" or folder.parent != target / "reports" or not folder.name.startswith(digest[:12] + "-"):
        raise ValueError("请使用当前 sandbox 内对应 ZIP 的 result.json")
    report, token = document(path)
    items = report.get("items")
    if (report.get("mode") != "apply" or report.get("reportDirectory") != str(folder)
            or report.get("packageSha256") != digest or report.get("source") != catalog.source
            or not isinstance(items, list) or len(items) != len(catalog.items)):
        raise ValueError("报告与迁移包或目标目录不匹配")
    for item, record in zip(catalog.items, items, strict=True):
        if (not isinstance(record, dict) or "sourceId" not in record or "targetId" not in record
                or type(record["sourceId"]) is not type(item.id) or record["sourceId"] != item.id
                or record.get("sha256") != item.sha256):
            raise ValueError("报告条目与 ZIP 不匹配")
        status, key = record.get("status"), record["targetId"]
        if (not isinstance(status, str) or status not in WITH_TARGET | WITHOUT_TARGET
                or (status in WITH_TARGET and (type(key) is not int or key <= 0))
                or (status in WITHOUT_TARGET and key is not None)
                or (status == "imported" and item.id is None)
                or (status == "queued" and item.id is not None)):
            raise ValueError("报告状态与来源或目标 ID 不匹配")
    if (report.get("counts") != dict(Counter(r["status"] for r in items))
            or any(type(n) is not int for n in report["counts"].values())):
        raise ValueError("报告条目数量不一致")
    receipt = target / ".migration-receipts" / (folder.name + ".json")
    if not os.path.lexists(receipt):
        check_legacy(folder, report, catalog)
        return report, token, None
    evidence, _ = document(receipt)
    files = evidence["files"]
    if files.get("result.json") != token:
        raise ValueError("result.json 已改变")
    for name in ("plan.json", "progress.jsonl", "drafts.json"):
        file = folder / name
        if name == "drafts.json" and name not in files and not os.path.lexists(file):
            continue
        check_root(file, directory=False)
        if checksum_checked(file) != files.get(name):
            raise ValueError(f"{name} 已改变")
    return report, token, evidence


def check_published(db: Session, target: Path, item: Picture, key: int, raw: bytes, ext: str,
                    evidence: dict | None, at: str | None, writing: bool) -> tuple[ArchiveItem | None, bool, list[str]]:
    row = db.get(ArchiveItem, key, with_for_update=writing)
    if row is None:
        return None, False, ["missing"]
    issues = inspect_imported(db, target / "media", row, item, raw, ext)
    done = False
    if row.deleted_at is not None:
        done = bool(at and utc(row.deleted_at) == datetime.fromisoformat(at) and row.updated_at == row.deleted_at)
        if not done:
            issues.append("deleted")
    if evidence:
        stamp = evidence["published"].get(item.sha256)
        if (not stamp or stamp[0] != key or stamp[3] != row.media_version
                or utc(datetime.fromisoformat(stamp[1])) != utc(row.created_at)
                or (not done and utc(datetime.fromisoformat(stamp[2])) != utc(row.updated_at))):
            issues.append("row_changed")
    return row, done, issues


def check_queue(media: TargetMedia, queue: Path, rollback: Path, digest: str, ext: str,
                evidence: dict | None, started: bool) -> tuple[Path, bool, list[str]]:
    stamp = evidence["queued"].get(digest) if evidence else None
    name = stamp[0] if stamp else f"{digest}.{ext}"
    if Path(name).name != name or not name.startswith(digest) or not name.endswith("." + ext):
        raise ValueError("待审文件名异常")
    source = queue / name
    saved = rollback / name
    moved = started and os.path.lexists(saved)
    path = saved if moved else source
    issues = []
    if started:
        # A rename back to Inbox preserves every field of the original file stamp.
        # Older interrupted rollbacks have no move journal and cannot disambiguate it.
        journal = rollback / "moves"
        if os.path.lexists(journal):
            check_root(journal)
            marker = journal / f"{digest}.json"
            if os.path.lexists(marker):
                recorded, _ = document(marker)
                if not moved or recorded.get("name") != name:
                    issues.append("changed_after_rollback")
        elif not moved or os.path.lexists(source):
            issues.append("untracked_quarantine")
    try:
        check_root(path, directory=False)
        stat = path.stat()
        if checksum_checked(path) != digest:
            issues.append("inbox_digest")
        if evidence and stamp != [name, stat.st_dev, stat.st_ino, stat.st_mtime_ns]:
            issues.append("inbox_replaced")
        if moved and os.path.lexists(source):
            # Interrupted between link and unlink. Only finish the exact same hard link.
            check_root(source, directory=False)
            if not saved.samefile(source):
                issues.append("inbox_collision")
            moved = False
    except (OSError, ValueError):
        issues.append("inbox_missing")
    if digest in media.current or digest in media.history:
        issues.append("already_reviewed")
    elif media.incomplete_ids:
        issues.append("incomplete_history")
    return source, moved, issues


def quarantine(source: Path, dest: Path) -> None:
    """Record the exclusive link before unlinking so even a partial batch is recoverable."""
    if not os.path.lexists(dest):
        os.link(source, dest, follow_symlinks=False)
    elif not dest.samefile(source):
        raise ValueError("隔离目录中已有其他文件")
    marker = dest.parent / "moves" / f"{source.name[:64]}.json"
    if not os.path.lexists(marker):
        save(marker, {"name": source.name})
    if not dest.samefile(source):
        raise ValueError("执行期间待审文件已被替换")
    source.unlink()


def backup_batch(folder: Path, package: Path, report: Path, digest: str, token: str) -> str:
    """Publish a verified input copy and rollback intent before the first change."""
    staged = Path(mkdtemp(dir=folder.parent, prefix=".pending-"))
    for path, name, expected in ((package, "package.zip", digest), (report, "result.json", token)):
        copy = staged / name
        if copy_source(Source.read(path), copy) != expected or checksum_checked(copy) != expected:
            raise ValueError("批次备份校验失败")
    now = datetime.now(timezone.utc).isoformat()
    (staged / "moves").mkdir(mode=0o700)
    save(staged / "intent.json", {"at": now, "reportSha256": token})
    staged.rename(folder)
    return now


def prior_intent(folder: Path, digest: str, token: str) -> str | None:
    if not os.path.lexists(folder):
        return None
    intent, _ = document(folder / "intent.json")
    for name, expected in (("package.zip", digest), ("result.json", token)):
        check_root(folder / name, directory=False)
        if checksum_checked(folder / name) != expected:
            raise ValueError("回滚备份已改变")
    if intent["reportSha256"] != token or not datetime.fromisoformat(intent["at"]).tzinfo:
        raise ValueError("回滚记录不匹配")
    return intent["at"]


def run(package: Path, report: Path, target: Path, engine: Engine, *, rollback: bool = False,
        confirm: str | None = None) -> dict:
    check_root(package, directory=False)
    before = Source.read(package)
    digest = checksum_checked(package)
    queue = target / "inbox"
    check_root(queue)
    check_root(queue / ".review.lock", directory=False)
    with ZipFile(package) as archive:
        catalog = validate(archive)
        if Source.read(package) != before:
            raise ValueError("迁移包已改变")
        with review_lock(queue), Session(engine) as db:
            data, token, evidence = check_report(report, catalog, digest, target)
            writing = confirm is not None
            if writing and (not rollback or confirm != token):
                raise ValueError("请使用 Rollback 预览中的报告 SHA-256 确认")
            if rollback and not evidence:
                raise ValueError("缺少本机批次凭据，只能进行只读验证")
            if writing:
                lock_writes(db)
            else:
                begin_request(db, write=False)
                if engine.dialect.name == "postgresql":
                    db.connection().exec_driver_sql("SET TRANSACTION READ ONLY")
            conn = db.connection()
            if conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() != REVISION:
                raise ValueError("目标 Schema 版本不匹配")
            if rollback and engine.dialect.name == "postgresql" and not conn.exec_driver_sql(
                "SELECT has_column_privilege('memes','deleted_at','UPDATE') "
                "AND has_column_privilege('memes','updated_at','UPDATE')"
            ).scalar_one():
                raise ValueError("缺少下架权限")
            folder = report.parent / "rollback"
            at = prior_intent(folder, digest, token)
            finished = os.path.lexists(folder / "completed.json")
            if finished:
                completed, _ = document(folder / "completed.json")
                if completed.get("reportSha256") != token:
                    raise ValueError("回滚完成记录与批次不一致")
            entries = []
            withdraw = []
            move = []
            media = None
            for item, record in zip(catalog.items, data["items"], strict=True):
                status = record["status"]
                entry = {**record, "verification": "skipped", "issues": []}
                entries.append(entry)
                if status not in ("imported", "queued"):
                    continue
                raw, ext = image_bytes(archive, item)
                if status == "imported":
                    row, done, issues = check_published(db, target, item, record["targetId"], raw, ext,
                                                        evidence, at, writing)
                    if row is not None and not done:
                        withdraw.append(row)
                else:
                    if media is None:
                        media = target_media(target / "media", *rows_in_transaction(db))
                    source, done, issues = check_queue(media, queue, folder, item.sha256, ext, evidence, at is not None)
                    if not done:
                        move.append(source)
                if finished and not done and "changed_after_rollback" not in issues:
                    issues.append("changed_after_rollback")
                entry["issues"] = issues
                entry["verification"] = "blocked" if issues else "rolled_back" if done else "verified"

            counts = dict(Counter(e["verification"] for e in entries))
            result = dict(reportSha256=token, packageSha256=digest, trustedBatch=bool(evidence),
                          counts=counts, items=entries, ok="blocked" not in counts,
                          mode="verify" if not rollback else "rollback" if writing else "rollback-preview")
            if not rollback or not result["ok"]:
                return result
            result["withdrawIds"] = [r.id for r in withdraw]
            result["quarantine"] = [path.name for path in move]
            if not writing or finished or (not at and not withdraw and not move):
                return result
            if not at:
                at = backup_batch(folder, package, report, digest, token)
            assert evidence is not None
            when = datetime.fromisoformat(at)
            for row in withdraw:
                row.deleted_at = row.updated_at = when
            db.flush()
            for source in move:
                dest = folder / source.name
                stamp = evidence["queued"][source.name[:64]]
                check_root(source, directory=False)
                stat = source.stat()
                if stamp != [source.name, stat.st_dev, stat.st_ino, stat.st_mtime_ns] or checksum_checked(source) != source.name[:64]:
                    raise ValueError("执行期间待审文件发生变化，请重新核验")
                quarantine(source, dest)
            # A retry after an uncertain commit reconciles the timestamp and quarantined files.
            db.commit()
            for entry in entries:
                if entry["verification"] == "verified":
                    entry["verification"] = "rolled_back"
            result["counts"] = dict(Counter(e["verification"] for e in entries))
            result["backupDirectory"] = str(folder)
            save(folder / "completed.json", result)
            return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验迁入结果，或预览和确认本批次的可恢复下架")
    parser.add_argument("mode", choices=("verify-import", "rollback"))
    parser.add_argument("package", type=project_path)
    parser.add_argument("--sandbox", required=True, type=project_path)
    parser.add_argument("--report", required=True, type=project_path, help="本次 Apply 的 result.json")
    parser.add_argument("--confirm", help="只用于确认回滚，填入预览的 reportSha256")
    args = parser.parse_args(argv)
    if args.mode == "verify-import" and args.confirm is not None:
        parser.error("verify-import 为只读命令")
    try:
        with sandbox(args.sandbox) as engine:
            result = run(args.package, args.report, args.sandbox, engine,
                         rollback=args.mode == "rollback", confirm=args.confirm)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    except KeyboardInterrupt:
        print("已中断。请在同一 sandbox 使用原报告重新预览，再确认剩余操作。", file=sys.stderr)
    except ValidationError as exc:
        print(f"清单字段有误 {exc.errors(include_input=False)[0]['loc']}", file=sys.stderr)
    except SQLAlchemyError:
        print("请检查隔离库的连接、权限和 Schema。", file=sys.stderr)
    except (BadZipFile, OSError, ValueError, TypeError, KeyError, IndexError, RecursionError, NotImplementedError) as exc:
        print(f"批次检查失败，{exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
