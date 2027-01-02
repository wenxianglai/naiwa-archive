"""按原图摘要持久化两套探索页主题特征。推理进程和接口共用格式。"""
from hashlib import sha256
from pathlib import Path
from subprocess import SubprocessError
from tempfile import TemporaryDirectory

import numpy as np

from app.database import PROJECT, setting
from app.services.explore_rebuild import run_model
from app.services.gif import GifTooLarge, is_gif, read_media

WIDTH = 512


class PrecomputeError(OSError):
    """图片通过解码，但探索页特征未能写入。"""


def feature_directory() -> Path | None:
    directory = setting("NAIWA_EXPLORE_DUAL_DIR")
    return (PROJECT / directory).resolve() if directory else None


def read_version(directory: Path) -> bytes:
    try:
        version = (directory / "model").read_bytes()
    except FileNotFoundError:
        return b""
    return version if len(version) == 32 else b""


def precompute(raw: bytes | Path, digest: str, extension: str, *, directory: Path | None = None) -> None:
    if extension.lower() == "gif":
        return
    directory = directory or feature_directory()
    if directory is None:
        return
    try:
        _prepare(directory, raw, digest, extension)
    except (OSError, SubprocessError, GifTooLarge) as error:
        raise PrecomputeError("探索页特征生成失败，请检查模型和目录权限") from error


def _prepare(directory: Path, raw: bytes | Path, digest: str, extension: str) -> None:
    version = read_version(directory)
    if version and read_features(directory, version, digest) is not None:
        return
    # 恢复上架只在缺少特征时读取原图。模型只接收已核验的临时副本。
    if isinstance(raw, Path):
        with raw.open("rb") as stream:
            raw = read_media(stream)
        if sha256(raw).hexdigest() != digest:
            raise OSError("原图与图库摘要不符")
    if is_gif(raw):
        raise OSError("静态原图的格式与图库记录不符")
    with TemporaryDirectory() as folder:
        path = Path(folder) / f"original.{extension}"
        path.write_bytes(raw)
        run_model("precompute_explore.py", ["--image", str(path)],
                  {"NAIWA_EXPLORE_DUAL_DIR": str(directory)}, timeout=180)
    version = read_version(directory)
    if not version or read_features(directory, version, digest) is None:
        raise OSError("探索页双模型特征不完整")


def bind_version(directory: Path, version: bytes) -> None:
    """不同权重不能混合比较。多个收录进程只能发布同一份版本标识。"""
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / "model"
    if not marker.exists():
        with TemporaryDirectory(dir=directory) as temp:
            path = Path(temp) / "version"
            path.write_bytes(version)
            try:
                marker.hardlink_to(path)
            except FileExistsError:
                pass
    if marker.read_bytes() != version:
        raise ValueError("双模型版本已变化，请在新目录重建后切换")


def _path(directory: Path, digest: str) -> Path:
    if len(digest) != 64 or not all(c in "0123456789abcdef" for c in digest):
        raise ValueError("图片摘要无效")
    return directory / digest[:2] / digest


def _valid(vectors: np.ndarray) -> bool:
    return vectors.shape == (2, WIDTH) and bool(np.all(np.abs(np.linalg.norm(vectors, axis=1) - 1) <= .001))


def read_features(directory: Path, version: bytes, digest: str) -> np.ndarray | None:
    try:
        data = _path(directory, digest).read_bytes()
    except OSError:
        return None
    if len(data) != 32 + 2 * WIDTH * 4:
        return None
    if sha256(version + digest.encode() + data[32:]).digest() != data[:32]:
        return None
    vectors = np.frombuffer(data, "<f4", offset=32).reshape(2, WIDTH)
    return vectors if _valid(vectors) else None


def save_features(directory: Path, version: bytes, digest: str, vectors: np.ndarray) -> None:
    vectors = np.asarray(vectors, dtype="<f4")
    if not _valid(vectors):
        raise ValueError("双模型主题特征无效")
    target = _path(directory, digest)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = vectors.tobytes()
    with TemporaryDirectory(dir=target.parent) as temp:
        path = Path(temp) / "features"
        path.write_bytes(sha256(version + digest.encode() + data).digest() + data)
        path.replace(target)
