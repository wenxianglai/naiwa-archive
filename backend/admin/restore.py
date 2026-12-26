"""只在本机管理端运行去水印高清模型。预览和入库分别核对原件与修复图的摘要。"""
import json
import os
import re
import subprocess
from contextlib import suppress
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread, Timer
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel

from admin.manage import validated_image
from app.database import PROJECT, setting
from app.services.ingest import decode

SCRIPT = PROJECT / "backend" / "scripts" / "restore_images.py"
_running = Lock()


class Preview(BaseModel):
    issues: list[Literal["watermark", "unclear"]]
    restored: str | None = None


def add_reports(root: Path, pictures: list[dict]) -> None:
    folder = root / ".restore"
    with suppress(OSError, RuntimeError):
        if folder.resolve() != root.resolve() / ".restore" or not folder.is_dir():
            return
        waiting = {p["digest"]: p for p in pictures if p["state"] == "waiting"}
        if not waiting:
            return
        for file in folder.glob("*.json"):
            with suppress(OSError, ValueError):
                if file.stem in waiting and not file.is_symlink() and file.is_file() and file.stat().st_size < 4096:
                    waiting[file.stem]["restore_issues"] = Preview.model_validate_json(file.read_bytes()).issues


def _target(root: Path, digest: str) -> Path:
    if re.fullmatch("[0-9a-f]{64}", digest):
        with suppress(OSError, RuntimeError):
            path = root.resolve() / ".restore" / f"{digest}.png"
            if path.resolve() == path:
                return path
    raise HTTPException(404, "找不到修复图")


def _cached(target: Path) -> tuple[Preview, bytes | None] | None:
    report = target.with_suffix(".json")
    with suppress(OSError, ValueError):
        if report.is_symlink() or not report.is_file() or report.stat().st_size > 4096:
            return None
        result = Preview.model_validate_json(report.read_bytes())
        if not result.issues and result.restored is None:
            return result, None
        if result.issues and result.restored and target.is_file():
            raw = target.read_bytes()
            if sha256(raw).hexdigest() == result.restored:
                return result, raw
    return None


def read_preview(root: Path, digest: str, restored: str) -> bytes:
    cached = _cached(_target(root, digest))
    if cached and cached[0].restored == restored and cached[1] is not None:
        return cached[1]
    raise HTTPException(409, "修复图已改变或不存在，请重新预览")


def _command() -> tuple[list[str], dict[str, str]]:
    models = PROJECT / Path(setting("NAIWA_YOLO_MODELS", str(PROJECT.parent / "naiwa-yolo-model"))).expanduser()
    if not (models / "model/restore.pt").is_file() or not (models / "scripts/restore.py").is_file():
        raise HTTPException(503, "找不到去水印高清模型，请检查 NAIWA_YOLO_MODELS")
    python = setting("NAIWA_RESTORE_PYTHON")
    command = [python, "-I"] if python else ["uv", "run"]
    env = os.environ.copy()
    for key in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
        env.pop(key, None)
    return [*command, str(SCRIPT), "--models", str(models)], env


def preview(root: Path, raw: bytes) -> Preview:
    digest = sha256(raw).hexdigest()
    target = _target(root, digest)
    cached = _cached(target)
    if cached:
        return cached[0]
    command, env = _command()
    if not _running.acquire(blocking=False):
        raise HTTPException(409, "模型正在处理另一张图片，请稍后再试")
    try:
        with validated_image():
            extension, source = decode(raw)
            source.close()
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent) as folder:
            snapshot = Path(folder) / f"source.{extension}"
            snapshot.write_bytes(raw)
            out = Path(folder) / "out"
            out.mkdir()
            subprocess.run([*command, "--source", snapshot, "--out", out],
                           check=True, timeout=300, cwd=PROJECT, env=env)
            report = out / f"{digest}.json"
            png = out / f"{digest}.png"
            generated = _cached(png)
            if not generated:
                raise ValueError("修复结果缺失或不一致")
            result, data = generated
            if data is not None:
                with validated_image():
                    kind, image = decode(data)
                    image.close()
                if kind != "png":
                    raise ValueError("模型没有生成 PNG")
                png.replace(target)
            report.replace(target.with_suffix(".json"))
            return result
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(504, "处理图片超时，请稍后再试") from exc
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        raise HTTPException(503, "处理失败，请检查模型环境和后台日志") from exc
    finally:
        _running.release()


class Job(BaseModel):
    id: str = ""
    state: Literal["idle", "running", "stopping", "stopped", "done", "failed"] = "idle"
    total: int = 0
    completed: int = 0
    failed: int = 0
    current: str | None = None
    counts: dict[str, int] = {"keep": 0, "erase": 0, "enhance": 0, "both": 0}
    error: str | None = None


class Jobs:
    def __init__(self, root: Path):
        self.root = root
        self.lock = Lock()
        self.job = Job()

    def status(self) -> Job:
        with self.lock:
            return self.job.model_copy(deep=True)

    def stop(self, job_id: str) -> Job:
        with self.lock:
            if job_id != self.job.id:
                raise HTTPException(409, "处理任务已改变，请刷新列表")
            if self.job.state == "running":
                self.job.state = "stopping"
            return self.job.model_copy(deep=True)

    def start(self, files: dict[str, Path]) -> Job:
        if not files:
            raise HTTPException(409, "选中的图片都不在待审核列表里了")
        command, env = _command()
        out = _target(self.root, next(iter(files))).parent
        with self.lock:
            if not _running.acquire(blocking=False):
                raise HTTPException(409, "模型正在处理图片，请稍后再试")
            self.job = Job(id=uuid4().hex, state="running", total=len(files))
            try:
                Thread(target=self._run, args=(files, [*command, "--worker", "--out", str(out)], env),
                       daemon=True).start()
            except RuntimeError as exc:
                _running.release()
                self.job.state = "failed"
                self.job.error = "无法启动修复任务"
                raise HTTPException(503, self.job.error) from exc
            return self.job.model_copy(deep=True)

    def _run(self, files: dict[str, Path], command: list[str], env: dict[str, str]) -> None:
        error = None
        try:
            with subprocess.Popen(command, cwd=PROJECT, env=env, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, encoding="utf-8") as proc:
                assert proc.stdin and proc.stdout
                for digest, path in files.items():
                    with self.lock:
                        if self.job.state == "stopping":
                            break
                        self.job.current = path.name
                    timeout = Timer(300, proc.kill)
                    timeout.start()
                    try:
                        print(json.dumps([str(path), digest]), file=proc.stdin, flush=True)
                        scene = proc.stdout.readline().strip()
                    finally:
                        timeout.cancel()
                    with self.lock:
                        if scene == "failed":
                            self.job.failed += 1
                        elif scene in self.job.counts:
                            self.job.counts[scene] += 1
                        else:
                            raise ValueError("模型未返回处理结果")
                        self.job.completed += 1
        except (OSError, ValueError, RuntimeError):
            error = "修复任务中断，请检查模型环境和后台日志"
        finally:
            with self.lock:
                self.job.current = None
                self.job.error = error
                self.job.state = "failed" if error else "stopped" if self.job.state == "stopping" else "done"
                _running.release()
