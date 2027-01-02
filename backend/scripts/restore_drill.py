"""Restore a trusted local backup to a new, isolated destination. Never switch .env."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Iterator

from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from app.database import PROJECT, database_url, setting
from app.services.gif import is_gif
from app.services.ingest import decode
from scripts import backup, backup_bundle as bundle, storage_check, verification


def destination(folder: Path, name: str) -> Path:
    if not re.fullmatch(r"naiwa_restore_[a-z0-9_]{1,40}", name):
        raise ValueError("隔离目标需要使用 naiwa_restore_ 开头的小写字母、数字和下划线")
    target = PROJECT / "storage/restores" / name
    media = PROJECT / Path(setting("NAIWA_STORAGE", "storage/postgres")).expanduser()
    bundle.destination(target, [folder, PROJECT / "inbox", media, backup.BACKUPS])
    return target


def empty_database(db: Connection) -> None:
    if db.exec_driver_sql("""
        SELECT EXISTS (
            SELECT FROM pg_namespace WHERE nspname NOT IN ('public','information_schema')
              AND nspname !~ '^pg_'
            UNION ALL SELECT FROM pg_class WHERE relnamespace='public'::regnamespace
            UNION ALL SELECT FROM pg_proc WHERE pronamespace='public'::regnamespace
            UNION ALL SELECT FROM pg_type WHERE typnamespace='public'::regnamespace
            UNION ALL SELECT FROM pg_largeobject_metadata
        ) OR NOT has_schema_privilege('public', 'CREATE')
    """).scalar_one():
        raise ValueError("隔离库已有对象或缺少权限，请使用全新空库")


@contextmanager
def isolated(name: str, full: bool, restore: bool) -> Iterator[Engine | None]:
    if not full:
        yield None
        return
    url = database_url()
    if not url.host or (url.host not in ("localhost", "127.0.0.1", "::1") and
                        not (url.host.startswith("/") and "," not in url.host)):
        raise ValueError("仅允许本机 PostgreSQL")
    if name == url.database:
        raise ValueError("目标不能是当前使用中的数据库")
    engine = create_engine(url.set(database=name), connect_args={"connect_timeout": 5,
                                                               "options": "-csearch_path=public"})
    try:
        with engine.begin() as db:
            if db.exec_driver_sql("SELECT current_database()").scalar_one() != name:
                raise ValueError("数据库名称与隔离目标不一致")
            if not db.exec_driver_sql("SELECT pg_try_advisory_xact_lock(3018751)").scalar_one():
                raise ValueError("隔离库正在使用，请稍后重试")
            if restore:
                empty_database(db)
            yield engine
    finally:
        engine.dispose()


def copy_snapshot(folder: Path, target: Path, expected: dict[str, str], info: dict) -> None:
    # Preserve the tree, including empty directories. Only address actual filesystem entries.
    if os.path.lexists(target):
        raise ValueError("隔离目录已存在，请使用新名称，或对上次成功的恢复运行 migration:verify")
    parent = target.parent
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if shutil.disk_usage(parent).free < info["bytes"] + 32 * bundle.MIB:
        raise ValueError("存放隔离副本的磁盘空间不足")
    target.mkdir(mode=0o700)
    data = target / "data"
    data.mkdir()

    def copy(src: Path, dst: Path):
        for entry in src.iterdir():
            bundle.checked_stat(entry)
            out = dst / entry.name
            if entry.is_dir():
                out.mkdir()
                copy(entry, out)
            else:
                key = entry.relative_to(folder).as_posix()
                digest = bundle.copy_source(bundle.Source.read(entry), out)
                if key != "checksums.json" and digest != expected.get(key):
                    raise ValueError("复制过程中备份发生变化，请重新校验")
    copy(folder, data)


def check_drafts(data: Path, states: dict[str, str]) -> dict:
    binary = shutil.which("bun")
    if not binary:
        raise ValueError("验证草稿需要 Bun 和 Frontend 依赖")
    result = subprocess.run([binary, "--no-install", "verify-drafts.mjs", str(data / bundle.DRAFTS)],
                            cwd=Path(__file__).resolve().parents[2] / "frontend",
                            input=json.dumps(states), capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise ValueError("草稿导入回读失败，请检查草稿格式、Bun 和 Frontend 依赖")
    return json.loads(result.stdout)


def check_inbox_copies(paths: list[Path]) -> None:
    """Checksums already match. Pick the copy whose suffix matches the shared content."""
    gif = next((p for p in paths if p.suffix.lower() == ".gif"), None)
    static = next((p for p in paths if p.suffix.lower() != ".gif"), None)
    if static is None:
        storage_check.verify_gif(paths[0])
        return
    with static.open("rb") as stream:
        header = stream.read(6)
    if is_gif(header):
        storage_check.verify_gif(gif or static)
    elif gif is not None:
        # A second name alone must not disguise a damaged GIF as a static image.
        if not header.startswith((b"\x89PNG\r\n", b"\xff\xd8\xff")):
            raise ValueError("图片格式不符")
        raw = static.read_bytes()
        try:
            _, image = decode(raw)
            image.close()
        except (OSError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
            raise ValueError("静态图片损坏") from exc


def inspect_target(data: Path, sums: dict[str, str], info: dict, engine: Engine | None) -> dict:
    warnings: list[str] = []
    errors: list[str] = []
    report: dict = {"kind": info["kind"], "revision": info.get("revision"), "files": info["files"],
                    "errors": errors, "warnings": warnings, "drafts": None}
    expected = info.get("verification")
    if engine is not None:
        gifs = info["revision"] in verification.GIF_REVISIONS
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as db:
            db.exec_driver_sql("SET TRANSACTION READ ONLY")
            errors.extend(verification.check_database(db, info["revision"]))
            actual = verification.capture(db, sums, info["revision"])
            states = verification.queue(sums, db, gifs=gifs)
        media = storage_check.scan(data / "media", engine, restore_revision=info["revision"])
        report["media"] = {"originals": media.originals, "previews": media.previews,
                           "avatars": media.avatars, "history": media.history}
        errors.extend(sorted({issue.code for issue in media.errors}))
        warnings.extend(sorted({issue.code for issue in media.warnings}))
    else:
        gifs = isinstance(expected, dict) and expected.get("version") == 3
        actual = verification.capture(None, sums, legacy_inbox=not gifs)
        states = verification.queue(sums, None, gifs=gifs)
    # Backups predating GIF support can contain unrelated, previously ignored files.
    if gifs:
        groups: dict[str, list[Path]] = {}
        for path, digest, state in verification.inbox_files(sums):
            # Accepted media was checked by storage_check. Never let a rejected
            # copy stand in for a waiting one, even when their hashes match.
            if states[digest] == state:
                groups.setdefault(digest, []).append(data / path)
        for digest, paths in groups.items():
            try:
                check_inbox_copies(paths)
            except ValueError:
                if states[digest] == "rejected":
                    if "corrupt_rejected_inbox_gif" not in warnings:
                        warnings.append("corrupt_rejected_inbox_gif")
                    continue
                errors.append("corrupt_inbox_gif")
                break
            except OSError:
                errors.append("unreadable_inbox_file")
                break
    report["counts"] = actual["counts"]
    if expected is None:
        warnings.append("缺少同批次统计，只能检查恢复后的内部一致性")
    else:
        errors.extend(verification.differences(expected, actual))
    if info.get("drafts") is None:
        warnings.append("备份不含浏览器草稿")
    else:
        drafts = check_drafts(data, states)
        report["drafts"] = drafts
        if sum(drafts.values()) != info["drafts"]["records"]:
            errors.append("draft_count")
        if drafts["missing"] or drafts["decided"]:
            warnings.append("有未匹配或已处理的草稿，仅在隔离内存中导入待审项")
    report["status"] = "blocked" if errors else "warning" if warnings else "passed"
    return report


def run(folder: Path, name: str, *, restore: bool, trusted: bool = False) -> dict:
    bundle.check_root(folder)
    if folder.name.startswith(".incomplete-") or not (folder / "manifest.json").is_file():
        raise ValueError("仅支持已完成的 Inbox 或 Full Backup，旧 pg-* 请使用原 restore")
    target = destination(folder, name)
    sums = backup.verify(folder, check_dump=True, pending=True)
    info = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    full = info["kind"] == "full"
    if full and info.get("revision") not in verification.SUPPORTED_REVISIONS:
        supported = "、".join(verification.SUPPORTED_REVISIONS)
        raise ValueError(f"此版本的 Full Restore 仅支持 {supported}，请用匹配的代码版本恢复")
    if restore and full and not trusted:
        raise ValueError("Full Restore 会执行 dump，仅对本人可信备份显式使用 --trusted")
    receipt = target / "completed.json"
    batch = {"manifest": sums["manifest.json"], "checksums": bundle.checksum(folder / "checksums.json"),
             "target": name}
    data = target / "data"
    if not restore:
        bundle.check_root(target)
        if not os.path.lexists(receipt):
            raise ValueError("找不到成功恢复记录，可能上次已中断，请另选空库和新名称")
        bundle.check_root(receipt, directory=False)
        if json.loads(receipt.read_text(encoding="utf-8")) != batch:
            raise ValueError("目标与备份批次不一致")
    with isolated(name, full, restore) as engine:
        if restore:
            copy_snapshot(folder, target, sums, info)
        if (backup.verify(data, pending=True) != sums
                or bundle.checksum(data / "checksums.json") != batch["checksums"]):
            raise ValueError("隔离副本和原始备份不一致")
        if engine is not None and restore:
            with engine.connect() as db:
                empty_database(db)
            backup.utility("pg_restore", engine.url, "--no-owner", "--no-privileges", "--single-transaction",
                           "--exit-on-error", "-n", "public", str(data / bundle.DUMP), quiet=True)
        report = inspect_target(data, sums, info, engine)
        if restore and not report["errors"]:
            with receipt.open("x", encoding="utf-8") as stream:
                json.dump(batch, stream)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="本机隔离恢复与复查，绝不切换当前图库")
    parser.add_argument("action", choices=["restore", "verify"])
    parser.add_argument("backup", type=backup.project_path, help="完整的 full-* 或 inbox-* 备份目录")
    parser.add_argument("--target", required=True, help="新的 naiwa_restore_* 隔离名称，Full 需先创建同名空数据库")
    parser.add_argument("--trusted", action="store_true", help="确认只从本人可信的 Full Backup 恢复")
    parser.add_argument("--json", action="store_true", help="仅显示汇总报告")
    args = parser.parse_args()
    try:
        report = run(args.backup, args.target, restore=args.action == "restore", trusted=args.trusted)
    except SQLAlchemyError:
        report = {"status": "blocked", "errors": ["无法核对隔离库，请检查本机空库、权限和 Schema 版本"]}
    except subprocess.SubprocessError:
        report = {"status": "blocked", "errors": ["外部命令失败，请检查 PostgreSQL 工具版本、磁盘空间和草稿环境"]}
    except (OSError, ValueError, RuntimeError) as exc:
        # The detailed file diagnostics from backup.verify are local-only.
        reason = str(exc).splitlines()[0] if str(exc) else "校验失败"
        if args.json and (isinstance(exc, OSError) or any(c in reason for c in ("/", "\\", "："))):
            reason = "文件或路径检查失败，请在本机用 backup:verify 查看详情"
        report = {"status": "blocked", "errors": [reason]}
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        title = {"passed": "通过", "warning": "有警告", "blocked": "阻塞"}[report["status"]]
        print(f"隔离恢复核对 · {title}")
        if "counts" in report:
            print(f"{report['kind']} · {report['files']} 个文件 · {report['revision'] or '无数据库'}")
            for key in ("counts", "media", "drafts"):
                if report.get(key):
                    print(key, " ".join(f"{name}={value}" for name, value in report[key].items()))
        for message in report.get("warnings", []):
            print("提醒", message)
        for message in report["errors"]:
            print("阻塞", message)
        if report["status"] == "blocked":
            print("不会覆盖或清除任何已有数据。若已开始写入，请保留现场，用新名称重试。")
        else:
            print(f"隔离目录 storage/restores/{args.target}/data/，当前配置和浏览器未切换。")
    return int(report["status"] == "blocked")


if __name__ == "__main__":
    sys.exit(main())
