"""Local PostgreSQL + media backup, checksum verification and isolated restore."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError

from app.database import PROJECT, database_url, storage_root

BACKUPS = PROJECT / "storage/backups"


def utility(command, url, *args):
    binary = shutil.which(command)
    if not binary and sys.platform == "darwin":
        binary = shutil.which(f"/Library/PostgreSQL/18/bin/{command}")
    if not binary:
        raise ValueError(f"找不到 {command}，请将 PostgreSQL 的 bin 目录加入 PATH 后重试")
    env = os.environ.copy()
    if url.password:
        env["PGPASSWORD"] = url.password
    subprocess.run([binary, "--no-password", "-h", url.host, "-p", str(url.port),
                    "-U", url.username, "-d", url.database, *args], check=True, env=env)


def inventory(folder):
    def digest(path):
        if path.is_symlink():
            raise ValueError("备份不能包含符号链接")
        with path.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    files = [folder / "archive.dump"]
    media = folder / "media"
    if not media.is_dir():
        raise ValueError("缺少 media 目录")
    files.extend(p for p in sorted(media.rglob("*")) if not p.is_dir() or p.is_symlink())
    return {p.relative_to(folder).as_posix(): digest(p) for p in files}


def verify(folder):
    expected = json.loads((folder / "checksums.json").read_text(encoding="utf-8"))
    if not isinstance(expected, dict):
        raise ValueError("备份校验清单格式错误")
    # 旧版 Windows 清单使用反斜线。不同键归一化后若重名，不能静默覆盖。
    normalized = {key.replace("\\", "/"): value for key, value in expected.items()}
    actual = inventory(folder)
    if actual != expected and (len(normalized) != len(expected) or actual != normalized):
        raise ValueError("备份文件校验不一致，已停止")
    print(f"校验通过：{len(expected)} 个文件")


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


def restore(folder, target):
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("create")
    sub.add_parser("verify").add_argument("folder", type=Path)
    recovery = sub.add_parser("restore")
    recovery.add_argument("folder", type=Path)
    recovery.add_argument("target")
    args = parser.parse_args()
    try:
        if args.action == "create":
            backup()
        elif args.action == "verify":
            verify(args.folder)
        else:
            restore(args.folder, args.target)
    except (OSError, ValueError, subprocess.CalledProcessError, SQLAlchemyError) as exc:
        sys.exit(f"未完成：{exc}")
