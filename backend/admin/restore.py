import json
import os
import sys
import re
import signal
import subprocess
from contextlib import contextmanager, suppress
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread, Timer
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from admin.manage import validated_image
from app.database import PROJECT, setting
from app.light_models import light_models, light_python
from app.services.ingest import decode
from scripts.restore_images import LIGHT_CACHE, REPORT_VERSION, SCENE_ISSUES, check_models, read_reviews

SCRIPT = PROJECT / "backend" / "scripts" / "restore_images.py"
_running = Lock()


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: int = Field(exclude=True)
    review: dict | None = Field(default=None, exclude=True)
    issues: list[Literal["watermark", "unclear"]]
    restored: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")


def _report_folder(root: Path, light: Path | None) -> Path:
    folder = root.resolve() / ".restore"
    return folder / LIGHT_CACHE if light else folder


def _read_report(file: Path) -> Preview | None:
    with suppress(OSError, ValueError):
        if not file.is_symlink() and file.is_file() and file.stat().st_size <= 4096:
            return Preview.model_validate_json(file.read_bytes())
    return None


def _reviews(folder: Path) -> dict[str, dict]:
    try:
        return read_reviews(folder)
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "无法读取人工复审记录，请检查 .restore/scenes.json") from exc


def _current(file: Path, review: dict | None) -> Preview | None:
    report = _read_report(file)
    if report is None or report.version != REPORT_VERSION or report.review != review:
        return None
    if not report.issues and report.restored is not None:
        return None
    if review and not set(SCENE_ISSUES[review["scene"]]).issubset(report.issues):
        return None
    return report


def require_scan(root: Path, digest: str, *, bulk: bool = False) -> None:
    target = _target(root, digest, light_models())
    report = _current(target.with_suffix(".json"), _reviews(root / ".restore").get(digest))
    if report is None:
        raise HTTPException(409, "请先完成水印检测，再审核通过")
    if "watermark" in report.issues:
        raise HTTPException(409, "检测到疑似水印，不能发布这张图片")
    if bulk and report.issues:
        raise HTTPException(409, "图片待修复，请单独审核")


def check_new_file(root: Path, raw: bytes) -> None:
    """修复、换图和重新上架时，核对最终文件。"""
    preview(root, raw, scan_only=True)
    require_scan(root, sha256(raw).hexdigest())


def check_original(root: Path, path: Path, digest: str) -> None:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise HTTPException(409, "无法读取待上架的原图") from exc
    if sha256(raw).hexdigest() != digest:
        raise HTTPException(409, "原图已改变，请刷新后重试")
    check_new_file(root, raw)


def add_reports(root: Path, pictures: list[dict]) -> None:
    waiting = {p["digest"]: p for p in pictures if p["state"] == "waiting"}
    if not waiting:
        return
    try:
        folder = _report_folder(root, light_models())
        if not folder.is_dir() or folder.resolve() != folder:
            return
        reviews = read_reviews(root / ".restore")
    except (OSError, RuntimeError, ValueError):
        return
    with suppress(OSError):
        for file in folder.glob("*.json"):
            if file.stem in waiting and (report := _current(file, reviews.get(file.stem))):
                waiting[file.stem]["restore_issues"] = report.issues


def _target(root: Path, digest: str, light: Path | None) -> Path:
    if re.fullmatch("[0-9a-f]{64}", digest):
        with suppress(OSError, RuntimeError):
            path = _report_folder(root, light) / f"{digest}.png"
            if path.resolve() == path:
                return path
    raise HTTPException(404, "找不到修复图")


def _cached(target: Path, review_dir: Path) -> tuple[Preview, bytes | None] | None:
    review = _reviews(review_dir).get(target.stem)
    result = _current(target.with_suffix(".json"), review)
    if result is None:
        return None
    if not result.issues and result.restored is None:
        return result, None
    with suppress(OSError):
        if result.issues and result.restored and target.is_file():
            raw = target.read_bytes()
            if sha256(raw).hexdigest() == result.restored:
                return result, raw
    return None


def read_preview(root: Path, digest: str, restored: str) -> bytes:
    cached = _cached(_target(root, digest, light_models()), root / ".restore")
    if cached and cached[0].restored == restored and cached[1] is not None:
        return cached[1]
    raise HTTPException(409, "修复图已改变或不存在，请重新预览")


def _command(light: Path | None) -> tuple[list[str], dict[str, str]]:
    models = light or PROJECT / Path(setting("NAIWA_YOLO_MODELS", str(PROJECT.parent / "naiwa-yolo-model"))).expanduser()
    try:
        check_models(models, light=light is not None)
    except OSError as exc:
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


@contextmanager
def _deadline(proc: subprocess.Popen):
    expired = Event()

    def stop():
        expired.set()
        # uv 启动的 Python 子进程也持有输出管道，只结束 uv 无法唤醒 readline。
        if sys.platform == "win32":
            with suppress(OSError, subprocess.TimeoutExpired):
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], timeout=10,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
        proc.kill()

    timer = Timer(300, stop)
    timer.start()
    try:
        yield
    finally:
        timer.cancel()
        timer.join()
        if expired.is_set():
            raise subprocess.TimeoutExpired(proc.args, 300)


def _run_preview(command: list[str], env: dict[str, str]) -> None:
    with subprocess.Popen(command, cwd=PROJECT, env=env, start_new_session=True) as proc:
        with _deadline(proc):
            code = proc.wait()
        if code:
            raise subprocess.CalledProcessError(code, command)


@contextmanager
def _worker(command: list[str], env: dict[str, str]):
    with subprocess.Popen(command, cwd=PROJECT, env=env, start_new_session=True, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True, encoding="utf-8") as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                with _deadline(proc):
                    assert proc.stdin is not None
                    proc.stdin.close()
                    if proc.wait():
                        raise RuntimeError("模型进程异常退出")


def preview(root: Path, raw: bytes, *, scan_only: bool = False) -> Preview:
    digest = sha256(raw).hexdigest()
    light = light_models()
    target = _target(root, digest, light)
    review_dir = root.resolve() / ".restore"
    if scan_only:
        report_data = _current(target.with_suffix(".json"), _reviews(review_dir).get(digest))
        if report_data is not None:
            return report_data
    elif cached := _cached(target, review_dir):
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
            if scan_only:
                command = [*command, "--scan-only"]
            _run_preview([*command, "--source", str(snapshot), "--out", str(out),
                          "--review-dir", str(review_dir)], env)
            report = out / f"{digest}.json"
            png = out / f"{digest}.png"
            if scan_only:
                scan = _current(report, _reviews(review_dir).get(digest))
                if scan is None:
                    raise ValueError("水印检测未完成")
                report.replace(target.with_suffix(".json"))
                return scan
            generated = _cached(png, review_dir)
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

    def check_idle(self, digest: str) -> None:
        with self.lock:
            if digest in self.pending or digest in self.previews:
                raise HTTPException(409, "正在去水印高清，请等任务结束后再试")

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
        light = light_models()
        command, env = _command(light)
        out = _target(self.root, next(iter(files)), light).parent
        review_dir = self.root.resolve() / ".restore"
        _reviews(review_dir)
        command.extend(["--worker", "--out", str(out), "--review-dir", str(review_dir)])
        with self.lock:
            if not _running.acquire(blocking=False):
                raise HTTPException(409, "模型正在处理图片，请稍后再试")
            self.job = Job(id=uuid4().hex, state="running", total=len(files))
            try:
                Thread(target=self._run, args=(files, command, env), daemon=True).start()
            except RuntimeError as exc:
                _running.release()
                self.job.state = "failed"
                self.job.error = "无法启动修复任务"
                raise HTTPException(503, self.job.error) from exc
            self.pending = set(files)
            return self.job.model_copy(deep=True)

    def _run(self, files: dict[str, Path], command: list[str], env: dict[str, str]) -> None:
        error = None
        try:
            with _worker(command, env) as proc:
                assert proc.stdin and proc.stdout
                for digest, path in files.items():
                    with self.lock:
                        if self.job.state == "stopping":
                            break
                        self.job.current = path.name
                    with _deadline(proc):
                        print(json.dumps([str(path), digest]), file=proc.stdin, flush=True)
                        scene = proc.stdout.readline().strip()
                    with self.lock:
                        if scene == "failed":
                            self.job.failed += 1
                        elif scene in self.job.counts:
                            self.job.counts[scene] += 1
                        else:
                            raise ValueError("模型未返回处理结果")
                        self.job.completed += 1
                        self.pending.remove(digest)
        except subprocess.TimeoutExpired:
            error = "处理图片超时，请稍后再试"
        except (OSError, ValueError, RuntimeError):
            error = "修复任务中断，请检查模型环境和后台日志"
        finally:
            with self.lock:
                self.pending.clear()
                self.job.current = None
                self.job.error = error
                self.job.state = "failed" if error else "stopped" if self.job.state == "stopping" else "done"
                _running.release()
