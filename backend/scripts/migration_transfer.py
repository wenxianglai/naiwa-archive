"""C4.2 offline transfer for small published-only C1 packages. No database or network."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
import sys
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZipFile

from cryptography.fernet import Fernet, InvalidToken

from scripts.backup_bundle import check_root, Source
from scripts.migration_validation import validate

# Fernet needs the entire file in memory. Split batches before sealing.
MAX_BYTES = 24 * 1024 * 1024


def read(path: Path, limit: int) -> bytes:
    check_root(path, directory=False)
    before = Source.read(path)
    if not 0 < before.size <= limit:
        raise ValueError("文件大小异常，请分批处理")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) != before.size or before != Source.read(path):
        raise ValueError("读取时源文件发生变化")
    return data


def verify(raw: bytes, expected: str) -> int:
    if len(raw) > MAX_BYTES or sha256(raw).hexdigest() != expected:
        raise ValueError("ZIP 摘要或大小不符")
    with ZipFile(BytesIO(raw)) as archive:
        catalog = validate(archive)
    if (catalog.includes_inbox or catalog.includes_drafts or
            any(not item.id or item.previous or item.media_owner or item.incomplete_history for item in catalog.items)):
        raise ValueError("只接受已上架、无历史冲突的批次")
    return len(catalog.items)


def private_folder(folder: Path) -> None:
    check_root(folder)
    info = folder.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("请使用当前用户的独立 0700 目录")


def publish(path: Path, data: bytes) -> None:
    private_folder(path.parent)
    with NamedTemporaryFile(dir=path.parent) as staged:
        staged.write(data)
        staged.flush()
        os.fsync(staged.fileno())
        os.link(staged.name, path)


def transfer(action: str, source: Path, output: Path, expected: str, keys: Path | None) -> dict:
    if os.name != "posix" or not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise ValueError("需要 POSIX 私有目录与独立核对的 SHA-256")
    private_folder(output)
    name = "naiwa-migration-" + expected
    if action == "seal" and keys is not None:
        private_folder(keys)
        if any(a.resolve().is_relative_to(b.resolve()) for a, b in ((keys, output), (output, keys))):
            raise ValueError("密钥与传输目录必须分离")
        raw = read(source, MAX_BYTES)
        count = verify(raw, expected)
        key = Fernet.generate_key()
        token = Fernet(key).encrypt(raw)
        if Fernet(key).decrypt(token) != raw:
            raise ValueError("本地解密复核失败")
        path = output / (name + ".fernet")
        if os.path.lexists(path):
            raise FileExistsError
        publish(keys / (name + ".key"), key)
        publish(path, token)
    elif action == "open" and keys is None:
        # Pass the key through a private pipe. Never use argv, environment, or a terminal prompt.
        if sys.stdin.isatty():
            raise ValueError("需要私有管道")
        key = sys.stdin.buffer.read(46).strip()
        token = read(source, 2 * MAX_BYTES)
        raw = Fernet(key).decrypt(token)
        count = verify(raw, expected)
        path = output / (name + ".zip")
        publish(path, raw)
    else:
        raise ValueError("参数组合错误")
    return dict(file=path.name, count=count, sha256=expected, encryptedSha256=sha256(token).hexdigest())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="离线加密或核验已上架批次，不上传、不入库")
    parser.add_argument("action", choices=("seal", "open"))
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--keys", type=Path)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(transfer(args.action, args.source, args.output, args.sha256, args.keys)))
    except (ValueError, OSError, BadZipFile, InvalidToken, KeyError, TypeError, RecursionError,
            NotImplementedError) as error:
        print("已停止，核对目录权限、已有文件、密钥和批次摘要。", type(error).__name__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
