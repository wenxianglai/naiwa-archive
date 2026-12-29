"""Local PostgreSQL + media backup, checksum verification and isolated restore."""
import argparse
from contextlib import nullcontext
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys

from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError

from app.database import PROJECT, database_url, setting, storage_root
from scripts import backup_bundle as bundle
from scripts.inbox_files import review_lock
from scripts.verification import SUPPORTED_REVISIONS, capture

BACKUPS = PROJECT / "storage/backups"


def postgres_tool(command):
    binary = shutil.which(command)
    if not binary and sys.platform == "win32":
        root = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PostgreSQL"
        if root.is_absolute() and root.is_dir():
            versions = (p for p in root.iterdir() if p.name.isdecimal())
            for version in sorted(versions, key=lambda p: int(p.name), reverse=True):
                candidate = version / "bin" / (command + ".exe")
                if candidate.is_file():
                    return str(candidate)
    if not binary and sys.platform == "darwin":
        binary = shutil.which(f"/Library/PostgreSQL/18/bin/{command}")
    if not binary:
        raise ValueError(f"找不到 {command}，请将 PostgreSQL 的 bin 目录加入 PATH 后重试")
    return binary


def utility(command, url, *args, quiet=False):
    binary = postgres_tool(command)
    env = os.environ.copy()
    if url.password:
        env["PGPASSWORD"] = url.password
    subprocess.run([binary, "--no-password", "-h", url.host, "-p", str(url.port),
                    "-U", url.username, "-d", url.database, *args], check=True, env=env,
                   stderr=subprocess.PIPE if quiet else None)


def is_plain_directory(path: Path, *, missing_ok: bool = False) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return missing_ok
    # Windows 目录联接的类型仍是目录，需要另外检查重解析标记。
    return stat.S_ISDIR(info.st_mode) and not getattr(info, "st_reparse_tag", 0)


def inventory(folder: Path) -> dict[str, str]:
    def digest(path: Path) -> str:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError(f"备份不能包含符号链接、目录联接或特殊文件：{path}")
        with path.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()

    media = folder / "media"
    if not is_plain_directory(folder) or not is_plain_directory(media):
        raise ValueError("备份目录或 media 目录缺失，或为符号链接、目录联接")
    files = {"archive.dump": digest(folder / "archive.dump")}

    def collect(directory: Path) -> None:
        for path in sorted(directory.iterdir()):
            if is_plain_directory(path):
                collect(path)
            else:
                files[path.relative_to(folder).as_posix()] = digest(path)
    collect(media)
    return files


def _manifest(pairs: list[tuple[str, str]]) -> dict[str, str]:
    result: dict[str, str] = {}
    for name, value in pairs:
        # Older Windows manifests used backslashes.
        key = name.replace("\\", "/")
        if key in result:
            raise ValueError(f"备份文件校验不一致，清单路径重复：{key}")
        if not isinstance(value, str) or not re.fullmatch("[a-f0-9]{64}", value):
            raise ValueError(f"备份校验清单格式错误：{key}")
        result[key] = value
    return result


def verify(folder: Path, *, check_dump: bool = False, pending: bool = False) -> dict[str, str]:
    if folder.name.startswith(".incomplete-") and not pending:
        raise ValueError("这是中断的备份，未完成最终检查")
    manifest = folder / "checksums.json"
    if not is_plain_directory(folder) or not stat.S_ISREG(manifest.lstat().st_mode):
        raise ValueError("备份目录或校验清单异常")
    expected = json.loads(manifest.read_text(encoding="utf-8"), object_pairs_hook=_manifest)
    if not isinstance(expected, dict):
        raise ValueError("备份校验清单格式错误")
    dump: Path | None
    if "manifest.json" in expected or (folder / "manifest.json").exists():
        actual, dump = bundle.inventory(folder)
    elif "archive.dump" in expected:
        actual, dump = inventory(folder), folder / "archive.dump"
    else:
        raise ValueError("备份校验清单格式错误")
    if actual != expected:
        problems = []
        for key in sorted(actual.keys() | expected.keys()):
            if key not in actual:
                problems.append(f"缺失 {key}")
            elif key not in expected:
                problems.append(f"多出 {key}")
            elif actual[key] != expected[key]:
                problems.append(f"内容变化 {key}")
        raise ValueError("备份文件校验不一致：\n" + "\n".join(problems))
    if "manifest.json" in actual:
        bundle.check_totals(folder, actual)
    if check_dump and dump is not None:
        # Decode all sections to the null device. Never connect to a database or execute SQL.
        command = [postgres_tool("pg_restore"), "--file", os.devnull, str(dump)]
        if pending:
            subprocess.run(command, check=True, stderr=subprocess.PIPE)
        else:
            subprocess.run(command, check=True)
    if not pending:
        note = "，dump 可读取" if check_dump and dump else ""
        print(f"校验通过：{len(expected)} 个文件" + (note if dump else "（Inbox 备份，无数据库）"))
    return actual


def backups(output: Path | None = None) -> list[Path]:
    base = output or BACKUPS
    if not base.exists():
        return []
    return sorted((p for p in base.iterdir() if p.name.startswith(("pg-", "inbox-", "full-")) and p.is_dir()),
                  key=lambda p: p.name.partition("-")[2], reverse=True)


def verify_backups(folder: Path | None, *, every: bool, check_dump: bool, output: Path | None = None) -> int:
    choices = [folder] if folder else backups(output)
    if not choices:
        raise ValueError("找不到备份目录")
    failed = False
    for path in choices if every else choices[:1]:
        print(f"检查 {path}", flush=True)
        try:
            verify(path, check_dump=check_dump)
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            print(f"校验失败：{path.name} · {exc}", file=sys.stderr)
            failed = True
    return int(failed)


def backup():
    url = database_url()
    folder = BACKUPS / datetime.now().strftime("pg-%Y%m%d-%H%M%S-%f")
    source = storage_root()
    if folder.resolve().is_relative_to(source):
        raise ValueError("备份目录不能位于媒体目录内")
    folder.mkdir(mode=0o700, parents=True)
    engine = create_engine(url)
    try:
        with engine.begin() as db:
            # Hold the same transaction lock as imports and local edits.
            db.exec_driver_sql("SELECT pg_advisory_xact_lock(3018751)")
            db.exec_driver_sql("SELECT 1 FROM public.memes LIMIT 1")
            utility("pg_dump", url, "-Fc", "-n", "public", "-f", str(folder / "archive.dump"))
            shutil.copytree(source, folder / "media", symlinks=True,
                            ignore=lambda path, names: {".restore"} if Path(path) == source else set())
    finally:
        engine.dispose()
    (folder / "checksums.json").write_text(json.dumps(inventory(folder), indent=2), encoding="utf-8")
    verify(folder)
    print(f"备份完成：{folder}")
    return folder


def snapshot(*, preview: bool, inbox_only: bool, output: Path, drafts: Path | None):
    inbox = PROJECT / "inbox"
    roots = {"inbox": inbox}
    bundle.check_root(inbox)
    configured = PROJECT / Path(setting("NAIWA_STORAGE", "storage/postgres")).expanduser()
    if output.resolve().is_relative_to(configured.resolve()):
        raise ValueError("备份目录不能位于媒体目录内")
    bundle.destination(output, [inbox] if inbox_only else [inbox, configured])
    if not preview and os.path.lexists(inbox / ".review.lock"):
        bundle.Source.read(inbox / ".review.lock")
    # Match Admin lock order. Preview must not create a lock file.
    with nullcontext() if preview else review_lock(inbox):
        if inbox_only:
            return bundle.create(roots, drafts, output, preview=preview, verify=lambda p: verify(p, pending=True),
                                 baseline=lambda sums: capture(None, sums))

        url = database_url()
        if not url.host or (url.host not in ("127.0.0.1", "localhost", "::1") and not url.host.startswith("/")):
            raise ValueError("Full Backup 仅支持本机 PostgreSQL")
        bundle.check_root(configured)
        roots["media"] = storage_root()
        engine = create_engine(url, connect_args={"connect_timeout": 5})
        try:
            with engine.begin() as db:
                if not preview:
                    db.exec_driver_sql("SELECT pg_advisory_xact_lock(3018751)")
                # Start the snapshot AFTER acquiring the write lock. The exported snapshot
                # pins pg_dump and our comparison fields to the same account and archive rows.
                with engine.connect().execution_options(isolation_level="REPEATABLE READ") as reader:
                    reader.exec_driver_sql("SET TRANSACTION READ ONLY")
                    revision, size = reader.exec_driver_sql(
                        "SELECT version_num, pg_database_size(current_database()) FROM public.alembic_version"
                    ).one()
                    reader.exec_driver_sql("SELECT 1 FROM public.memes LIMIT 1")
                    token = None if preview else reader.exec_driver_sql("SELECT pg_export_snapshot()").scalar_one()
                    return bundle.create(
                        roots, drafts, output, preview=preview, revision=revision, db_size=size,
                        dump=lambda path: utility("pg_dump", url, "-Fc", "-n", "public", "--snapshot", token,
                                                  "-f", str(path)),
                        baseline=(lambda sums: capture(reader, sums, revision)) if revision in SUPPORTED_REVISIONS else None,
                        verify=lambda p: verify(p, check_dump=True, pending=True))

        finally:
            engine.dispose()


def restore(folder, target):
    if (folder / "manifest.json").exists():
        raise ValueError("restore 仅支持原有 pg-* 备份，不能用于 Full 或 Inbox 备份")
    url = database_url()
    if not re.fullmatch(r"naiwa_restore_[a-z0-9_]{1,40}", target) or target == url.database:
        raise ValueError("仅允许恢复到独立的 naiwa_restore_* 空数据库")
    if url.host is None or (url.host not in ("localhost", "127.0.0.1", "::1") and not url.host.startswith("/")):
        raise ValueError("仅支持本机恢复")
    verify(folder)
    destination = PROJECT / "storage" / target
    if destination.exists() or destination.resolve() == storage_root():
        raise ValueError("恢复目录必须是独立的新目录")
    url = url.set(database=target)
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            if conn.exec_driver_sql("SELECT 1 FROM pg_class WHERE relnamespace = 'public'::regnamespace LIMIT 1").first():
                raise ValueError("目标 public 非空，已停止")
        shutil.copytree(folder / "media", destination)
        utility("pg_restore", url, "-n", "public", "--single-transaction", "--no-owner", "--no-privileges",
                str(folder / "archive.dump"))
        with engine.connect() as conn:
            print("恢复后总行数（含回收站）：", conn.exec_driver_sql("SELECT count(*) FROM public.memes").scalar())
        print(f"已恢复到 {target} 和 {destination}，当前配置未切换。")
    finally:
        engine.dispose()


def project_path(value: str) -> Path:
    return Path(os.path.abspath(PROJECT / Path(value).expanduser()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("create")
    for kind in ("preview", "inbox", "full"):
        action = sub.add_parser(kind)
        action.add_argument("--output", type=project_path, default=BACKUPS, help="备份父目录，默认 storage/backups")
        action.add_argument("--drafts", type=project_path, help="审核页导出的草稿 JSON")
        if kind == "preview":
            action.add_argument("--inbox-only", action="store_true", help="只估算 Inbox，不连接数据库")
    sub.add_parser("list").add_argument("--output", type=project_path)
    check = sub.add_parser("verify", help="默认校验最新的备份")
    check.add_argument("--output", type=project_path)
    selection = check.add_mutually_exclusive_group()
    selection.add_argument("folder", nargs="?", type=Path, help="备份目录路径")
    selection.add_argument("--all", action="store_true", help="校验全部备份")
    check.add_argument("--check-dump", action="store_true", help="额外用 pg_restore 解码，不执行恢复")
    recovery = sub.add_parser("restore")
    recovery.add_argument("folder", type=Path)
    recovery.add_argument("target")
    args = parser.parse_args()
    try:
        if args.action == "create":
            backup()
        elif args.action in ("preview", "inbox", "full"):
            snapshot(preview=args.action == "preview", inbox_only=args.action == "inbox" or getattr(args, "inbox_only", False),
                     output=args.output, drafts=args.drafts)
        elif args.action == "list":
            folders = backups(args.output)
            print("\n".join(map(str, folders)) or "没有备份")
        elif args.action == "verify":
            sys.exit(verify_backups(args.folder, every=args.all, check_dump=args.check_dump, output=args.output))
        else:
            restore(args.folder, args.target)
    except KeyboardInterrupt:
        raise SystemExit("已中断，未完成的临时目录不会发布为备份")
    except (OSError, ValueError, subprocess.CalledProcessError, SQLAlchemyError) as exc:
        sys.exit(f"未完成：{exc}")
