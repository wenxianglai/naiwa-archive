"""只在本机管理端运行去水印高清模型。预览和入库分别核对原件与修复图的摘要。"""
import json
import os
import re
import subprocess
from contextlib import contextmanager, suppress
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
from app.light_models import light_python
from app.services.ingest import decode
from scripts.restore_images import check_models

SCRIPT = PROJECT / "backend" / "scripts" / "restore_images.py"
_running = Lock()


class Preview(BaseModel):
    issues: list[Literal["watermark", "unclear"]]
    restored: str | None = None


def _read_report(file: Path) -> Preview | None:
    with suppress(OSError, ValueError):
        if not file.is_symlink() and file.is_file() and file.stat().st_size <= 4096:
            return Preview.model_validate_json(file.read_bytes())
    return None


def _light_models() -> Path | None:
    path = setting("NAIWA_LIGHT_MODELS")
    return PROJECT / Path(path).expanduser() if path else None


def _folder(root: Path, light: Path | None) -> Path:
    folder = root.resolve() / ".restore"
    return folder / "light" if light else folder


def add_reports(root: Path, pictures: list[dict]) -> None:
    with suppress(OSError, RuntimeError):
        folder = _folder(root, _light_models())
        if folder.resolve() != folder or not folder.is_dir():
            return
        waiting = {p["digest"]: p for p in pictures if p["state"] == "waiting"}
        if not waiting:
            return
        for file in folder.glob("*.json"):
            with suppress(OSError, ValueError):
                if file.stem in waiting and not file.is_symlink() and file.is_file() and file.stat().st_size < 4096:
                    report = Preview.model_validate_json(file.read_bytes())
                    waiting[file.stem]["restore_issues"] = report.issues
                    if report.issues and report.restored:
                        png = folder / f"{file.stem}.png"
                        if not png.is_symlink() and png.is_file():
                            waiting[file.stem]["restored"] = report.restored


def _target(root: Path, digest: str, light: Path | None) -> Path:
    if re.fullmatch("[0-9a-f]{64}", digest):
        with suppress(OSError, RuntimeError):
            path = _folder(root, light) / f"{digest}.png"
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
    cached = _cached(_target(root, digest, _light_models()))
    if cached and cached[0].restored == restored and cached[1] is not None:
        return cached[1]
    raise HTTPException(409, "修复图已改变或不存在，请重新预览")


def _command(light: Path | None) -> tuple[list[str], dict[str, str]]:
    models = light or PROJECT / Path(setting("NAIWA_YOLO_MODELS", str(PROJECT.parent / "naiwa-yolo-model"))).expanduser()
    try:
        check_models(models, light=bool(light))
    except FileNotFoundError as exc:
        key = "NAIWA_LIGHT_MODELS" if light else "NAIWA_YOLO_MODELS"
        raise HTTPException(503, f"找不到去水印高清模型，请检查 {key}") from exc
    python = setting("NAIWA_RESTORE_PYTHON")
    if light:
        command = [python or light_python(models), "-I", str(SCRIPT), "--light"]
    else:
        command = [python, "-I", str(SCRIPT)] if python else ["uv", "run", str(SCRIPT)]
    env = os.environ.copy()
    for key in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
        env.pop(key, None)
    return [*command, "--models", str(models)], env


def preview(root: Path, raw: bytes) -> Preview:
    digest = sha256(raw).hexdigest()
    light = _light_models()
    target = _target(root, digest, light)
    cached = _cached(target)
    if cached:
        return cached[0]
    command, env = _command(light)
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


Stage = Literal["loading", "detecting", "enhancing", "saving"]
Scene = Literal["keep", "erase", "enhance", "both", "failed"]
STAGE_PROGRESS: dict[Stage, float] = {
    "loading": 0.08,
    "detecting": 0.28,
    "enhancing": 0.68,
    "saving": 0.9,
}
SCENES: dict[str, Scene] = {
    "keep": "keep",
    "erase": "erase",
    "enhance": "enhance",
    "both": "both",
    "failed": "failed",
}
STAGES: dict[str, Stage] = {
    "loading": "loading",
    "detecting": "detecting",
    "enhancing": "enhancing",
    "saving": "saving",
}


class LastOutcome(BaseModel):
    name: str
    scene: Scene


class Job(BaseModel):
    id: str = ""
    state: Literal["idle", "running", "stopping", "stopped", "done", "failed"] = "idle"
    total: int = 0
    completed: int = 0
    failed: int = 0
    current: str | None = None
    stage: Stage | None = None
    stage_progress: float = 0.0
    last: LastOutcome | None = None
    counts: dict[str, int] = {"keep": 0, "erase": 0, "enhance": 0, "both": 0}
    error: str | None = None


class Jobs:
    def __init__(self, root: Path):
        self.root = root
        self.lock = Lock()
        self.job = Job()
        self.pending: set[str] = set()
        self.previews: set[str] = set()

    @contextmanager
    def checking(self, digest: str):
        with self.lock:
            if digest in self.previews:
                raise HTTPException(409, "正在检测这张图片，请稍后再试")
            self.previews.add(digest)
        try:
            yield
        finally:
            with self.lock:
                self.previews.remove(digest)

    def check_bulk(self, digest: str) -> None:
        with self.lock:
            if digest in self.pending or digest in self.previews:
                raise HTTPException(409, "正在去水印高清，请等任务结束后再试")
        report = _read_report(_target(self.root, digest, _light_models()).with_suffix(".json"))
        if report and report.issues:
            raise HTTPException(409, "图片待修复，请单独审核")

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
        light = _light_models()
        command, env = _command(light)
        out = _target(self.root, next(iter(files)), light).parent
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
            self.pending = set(files)
            return self.job.model_copy(deep=True)

    def _run(self, files: dict[str, Path], command: list[str], env: dict[str, str]) -> None:
        error = None
        loaded = False
        try:
            with subprocess.Popen(command, cwd=PROJECT, env=env, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, encoding="utf-8") as proc:
                assert proc.stdin and proc.stdout
                for digest, path in files.items():
                    with self.lock:
                        if self.job.state == "stopping":
                            break
                        initial_stage: Stage = "detecting" if loaded else "loading"
                        self.job.current = path.name
                        self.job.stage = initial_stage
                        self.job.stage_progress = STAGE_PROGRESS[initial_stage]
                    timeout = Timer(300, proc.kill)
                    timeout.start()
                    scene = ""
                    try:
                        print(json.dumps([str(path), digest]), file=proc.stdin, flush=True)
                        while True:
                            line = proc.stdout.readline()
                            if not line:
                                break
                            token = line.strip()
                            if token.startswith("stage:"):
                                step = STAGES.get(token.removeprefix("stage:"))
                                if step is not None:
                                    loaded = True
                                    with self.lock:
                                        self.job.stage = step
                                        self.job.stage_progress = STAGE_PROGRESS[step]
                                continue
                            scene = token
                            break
                    finally:
                        timeout.cancel()
                    loaded = True
                    with self.lock:
                        outcome = SCENES.get(scene)
                        if outcome == "failed":
                            self.job.failed += 1
                            self.job.last = LastOutcome(name=path.name, scene=outcome)
                        elif outcome is not None:
                            self.job.counts[outcome] += 1
                            self.job.last = LastOutcome(name=path.name, scene=outcome)
                        else:
                            raise ValueError("模型未返回处理结果")
                        self.job.stage = None
                        self.job.stage_progress = 0.0
                        self.job.completed += 1
                        self.pending.remove(digest)
        except (OSError, ValueError, RuntimeError):
            error = "修复任务中断，请检查模型环境和后台日志"
        finally:
            with self.lock:
                self.pending.clear()
                self.job.current = None
                self.job.stage = None
                self.job.stage_progress = 0.0
                self.job.error = error
                self.job.state = "failed" if error else "stopped" if self.job.state == "stopping" else "done"
                _running.release()
