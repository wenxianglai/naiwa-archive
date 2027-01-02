"""审核页和独立模型脚本共用的文件操作，只依赖标准库。"""
import os
import re
import sys
from contextlib import ExitStack, contextmanager, suppress
from hashlib import file_digest
from pathlib import Path
from stat import S_ISREG
from tempfile import mkdtemp


@contextmanager
def review_lock(inbox: Path):
    """送审和人工审核共用一把进程锁。进程结束时系统会释放锁。"""
    with (inbox / ".review.lock").open("a+b") as lock:
        lock.seek(0)
        if sys.platform == "win32":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def move_exclusive(source: Path, target: Path) -> None:
    if sys.platform == "win32":
        source.rename(target)
    else:
        os.link(source, target, follow_symlinks=False)
        source.unlink()


def move_without_overwrite(source: Path, target: Path, digest: str) -> Path:
    """由文件系统判定重名，避免检查完名字后又有别的文件写入。"""
    longer = f"{target.stem}-{digest[:8]}"
    attempt = 0
    while True:
        stem = target.stem if not attempt else longer if attempt == 1 else f"{longer}-{attempt}"
        dest = target.with_stem(stem)
        try:
            move_exclusive(source, dest)
        except FileExistsError:
            attempt += 1
            continue
        return dest


@contextmanager
def checked_file(path: Path, digest: str):
    """先取得独立路径，再核对实际内容。原路径上后来写入的文件不受影响。"""
    folder = Path(mkdtemp(dir=path.parent, prefix=".review-"))
    staged = folder / path.name
    try:
        if not S_ISREG(path.lstat().st_mode):
            raise OSError("图片已改变")
        path.rename(staged)
        if not S_ISREG(staged.lstat().st_mode):
            raise OSError("图片已改变")
        with staged.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != digest:
                raise OSError("图片已改变")
        yield staged
    finally:
        # 只清理空目录。恢复也失败时仍要保留文件，不能递归删除。
        if os.path.lexists(staged):
            move_without_overwrite(staged, path, digest)
        with suppress(OSError):
            folder.rmdir()


def move_copies(paths: list[Path], folder: Path, digest: str) -> list[Path]:
    """在审核锁内调用。等所有副本都核对通过，再按原文件名逐份归档。"""
    folder.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        staged = [stack.enter_context(checked_file(path, digest)) for path in paths]
        return [move_without_overwrite(copy, folder / copy.name, digest) for copy in staged]


def natural_key(path: Path):
    parts = re.split(r"([0-9]+)", path.name.casefold())
    return ([int(s) if i % 2 else s for i, s in enumerate(parts)], path.name)
