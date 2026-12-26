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
from pydantic import BaseModel, Field

from admin.manage import validated_image
from app.database import PROJECT, setting
from app.services.ingest import decode
from scripts.restore_images import REPORT_VERSION, SCENE_ISSUES, read_reviews

SCRIPT = PROJECT / "backend" / "scripts" / "restore_images.py"
_running = Lock()


class Preview(BaseModel):
    version: int = Field(default=1, exclude=True)
    review: dict | None = Field(default=None, exclude=True)
    issues: list[Literal["watermark", "unclear"]]
    restored: str | None = None


def _report_folder(root: Path) -> Path | None:
    folder = root / ".restore"
    with suppress(OSError, RuntimeError):
        if folder.is_dir() and folder.resolve() == root.resolve() / ".restore":
            return folder
    return None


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


def _issues(folder: Path, digest: str, reviews: dict[str, dict]) -> list[str] | None:
    if digest in reviews:
        return SCENE_ISSUES[reviews[digest]["scene"]]
    report = _read_report(folder / f"{digest}.json")
    # 旧版自动检测仍可提示单独审核，已撤销的人工复审不再生效。
    if report and report.review is None:
        return list(report.issues)
    return None


def add_reports(root: Path, pictures: list[dict]) -> None:
    folder = _report_folder(root)
    if folder is None:
        return
    waiting = {p["digest"]: p for p in pictures if p["state"] == "waiting"}
    if not waiting:
        return
    try:
        reviews = read_reviews(folder)
    except (OSError, ValueError):
        return
    candidates = waiting.keys() & reviews.keys()
    with suppress(OSError):
        candidates.update(file.stem for file in folder.glob("*.json") if file.stem in waiting)
    for digest in candidates:
        if (issues := _issues(folder, digest, reviews)) is not None:
            waiting[digest]["restore_issues"] = issues


def _target(root: Path, digest: str) -> Path:
    if re.fullmatch("[0-9a-f]{64}", digest):
        with suppress(OSError, RuntimeError):
            path = root.resolve() / ".restore" / f"{digest}.png"
            if path.resolve() == path:
                return path
    raise HTTPException(404, "找不到修复图")


def _cached(target: Path, review_dir: Path | None = None) -> tuple[Preview, bytes | None] | None:
    review = _reviews(review_dir or target.parent).get(target.stem)
    result = _read_report(target.with_suffix(".json"))
    if result is None or result.version != REPORT_VERSION or result.review != review:
        return None
    if review and result.issues != SCENE_ISSUES[review["scene"]]:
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
            _run_preview([*command, "--source", str(snapshot), "--out", str(out),
                          "--review-dir", str(target.parent)], env)
            report = out / f"{digest}.json"
            png = out / f"{digest}.png"
            generated = _cached(png, review_dir=target.parent)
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

    def check_bulk(self, digest: str) -> None:
        with self.lock:
            if digest in self.pending or digest in self.previews:
                raise HTTPException(409, "正在去水印高清，请等任务结束后再试")
        folder = _report_folder(self.root)
        if folder and _issues(folder, digest, _reviews(folder)):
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
        command, env = _command()
        out = _target(self.root, next(iter(files))).parent
        _reviews(out)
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
