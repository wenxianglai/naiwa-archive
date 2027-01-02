"""在独立进程里补建探索页特征，推理期间不占用 API 工作线程或数据库连接。"""
import logging
import os
from pathlib import Path
import subprocess
from threading import Lock, Thread
from time import monotonic

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database import PROJECT, begin_api_request, setting
from app.models import ArchiveItem

log = logging.getLogger(__name__)
RETRY_SECONDS = 300


def model_directory() -> Path:
    local = PROJECT / ".naiwa-explore"
    default = local if local.is_dir() else PROJECT.parent / "naiwa-yolo-model"
    models = setting("NAIWA_EXPLORE_MODELS") or setting("NAIWA_YOLO_MODELS") or str(default)
    return PROJECT / Path(models).expanduser()


def run_model(script: str, args: list[str], env: dict[str, str], *, timeout: int | None = None) -> None:
    python = setting("NAIWA_EXPLORE_PYTHON")
    runner = [python, "-X", "utf8"] if python else ["uv", "run", "--python", "3.12"]
    env = {**os.environ, "PYTHONUTF8": "1", "YOLO_OFFLINE": "true", **env}
    for name in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
        env.pop(name, None)
    env["PGOPTIONS"] = env.get("PGOPTIONS", "") + " -c default_transaction_read_only=on"
    subprocess.run([*runner, str(PROJECT / "backend/scripts" / script), *args], cwd=PROJECT, env=env,
                   check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=timeout,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class ExploreRebuild:
    def __init__(self, cache: Path, recovery: Path):
        self.cache = cache
        self.recovery = recovery
        self._lock = Lock()
        self._running = False
        self._waiting_for_peer = False
        self._retry_at = 0.0

    def ensure(self, root: Path, *, engine: Engine | None = None) -> bool:
        with self._lock:
            if self.cache.exists() or self.recovery.exists():
                return False
            if self._running:
                return True
            if monotonic() < self._retry_at:
                return self._waiting_for_peer
            # 空库和纯 GIF 图库没有待建特征。首次收录静态图后再启动，无需等重试计时。
            if engine is not None:
                with Session(engine) as db:
                    begin_api_request(db, write=False)
                    if db.scalar(select(ArchiveItem.id).where(ArchiveItem.visible("static")).limit(1)) is None:
                        return False
            # 缺模型时继续返回缩略图结果。不要在每次重试时短暂发布空进度。
            try:
                models = model_directory()
                for name in ("scripts/similar.py", "model/gallery.json", "model/similar.pt"):
                    if not (models / name).is_file():
                        raise FileNotFoundError(models / name)
            except OSError as error:
                log.warning("探索页无法读取模型文件 %s，请检查 NAIWA_EXPLORE_MODELS", error)
                self._waiting_for_peer = False
                self._retry_at = monotonic() + RETRY_SECONDS
                return False
            self._running = True
            Thread(target=self._run, args=(root, models), daemon=True, name="explore-rebuild").start()
            return True

    def _run(self, root: Path, models: Path) -> None:
        succeeded = False
        try:
            run_model("find_similar.py", ["--models", str(models), "--explore-only", "--if-missing"], {
                "NAIWA_STORAGE": str(root), "NAIWA_EXPLORE_CACHE": str(self.cache),
                "NAIWA_EXPLORE_RECOVERY_DIR": str(self.recovery.parent),
            })
            succeeded = True
        except (OSError, subprocess.CalledProcessError):
            log.exception("探索页自动重建失败，稍后重试")
        finally:
            with self._lock:
                self._running = False
                # 子进程正常退出但文件仍未发布，说明另一个进程持有重建锁。
                self._waiting_for_peer = succeeded
                if not self.recovery.exists() and not self.cache.exists():
                    self._retry_at = monotonic() + RETRY_SECONDS
