# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["ultralytics==8.4.253", "transformers==5.13.0", "torch==2.14.1", "torchvision==0.29.1"]
# ///
"""在模型持有者的电脑上运行，向线上管理端领取待审图片，只回传建议。"""
import argparse
from collections.abc import Callable
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass
from hashlib import sha256
from http.client import HTTPException, HTTPSConnection
import json
from multiprocessing import get_context
from multiprocessing.connection import Connection
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from typing import TYPE_CHECKING
import warnings

if TYPE_CHECKING or __package__:
    from . import ask_model
else:
    import ask_model

HOST = "admin.naiwa-archive.com"
ORIGIN = "https://" + HOST
KEY = "NAIWA_MODEL_WORKER_KEY"
FILES = ("gallery.json", "naiwa.pt", "tags.pt", "collections.pt")
LIMIT = 32 * 1024**2
FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG"}
HEARTBEAT_TIMEOUT = 5


class WorkerError(Exception):
    """只向操作者显示固定的提示，不回显响应、凭据、图片或模型异常。"""


class ModelUnavailable(WorkerError):
    """模型进程已退出或超时，停止领取后续任务。"""


@dataclass(frozen=True, repr=False)
class Claim:
    digest: str
    lease: str
    mime: str
    data: bytes


def access_token() -> str:
    try:
        result = subprocess.run(
            ["cloudflared", "access", "token", "--app=" + ORIGIN],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=30,
        )
        token = result.stdout.strip()
        if len(token) <= 16384 and re.fullmatch(rb"[\w-]+\.[\w-]+\.[\w-]+", token):
            return token.decode("ascii")
    except (OSError, subprocess.SubprocessError):
        pass
    raise WorkerError(f"请安装 cloudflared 并先运行 cloudflared access login -q {ORIGIN}")


def post(headers: dict[str, str], result: dict | None = None, *, heartbeat: bool = False) -> Claim | None:
    """只连接管理端的固定 HTTPS 地址，不跟随重定向或访问远端提供的 URL。"""
    body = None
    route = "/model-review/heartbeat" if heartbeat else "/model-review/claim"
    if result is not None:
        route = "/model-review/result"
        body = json.dumps(result, ensure_ascii=False, allow_nan=False).encode()
        headers = {**headers, "Content-Type": "application/json"}
    with closing(HTTPSConnection(HOST, timeout=HEARTBEAT_TIMEOUT if heartbeat else 30)) as connection:
        connection.request("POST", route, body=body, headers=headers)
        with connection.getresponse() as response:
            if response.status == 204:
                return None
            if result is not None and response.status == 409:
                print("任务已失效，已跳过。", flush=True)
                return None
            if response.status in (401, 403) or 300 <= response.status < 400:
                raise WorkerError(f"请核对 {KEY} 并重新运行 cloudflared access login -q {ORIGIN}")
            if response.status == 429 or response.status >= 500:
                raise HTTPException()
            if result is not None or heartbeat or response.status != 200:
                raise WorkerError("管理端未接受请求，请确认双方版本和配置。")
            digest = response.getheader("X-Naiwa-Digest") or ""
            lease = response.getheader("X-Naiwa-Lease") or ""
            if not re.fullmatch("[0-9a-f]{64}", digest) or not re.fullmatch("[0-9a-f]{32}", lease):
                raise WorkerError("管理端未返回有效的任务凭证。")
            mime = response.headers.get_content_type()
            return Claim(digest, lease, mime, response.read(LIMIT + 1))


def suggestion(row: dict, version: str) -> dict:
    def label(value: str) -> str:
        value = value.strip()
        if not (1 <= len(value) <= 40 and value.isprintable()):
            raise ValueError
        return value

    answer = row["answer"]
    if answer not in ("yes", "no", "unsure") or row["score"] is None or not isinstance(row["tag"], list):
        raise ValueError
    tags = list(dict.fromkeys(label(value) for value in row["tag"]))[:32]
    series = label(row["series"]) if row["series"] else None
    # Collector.title 是合集名。单图没有专门的命名模型，只组合 Tagger 确认的前两个标签。
    name = None
    if answer == "yes" and tags:
        title = " · ".join(tags[:2])
        name = title if len(title) <= 40 else tags[0]
    return dict(answer=answer, tag=tags, series=series, name=name, version=version)


def load(models: Path, folder: Path):
    os.environ["YOLO_OFFLINE"] = "true"
    version = ask_model.version_of(models, FILES)
    # 不读取模型持有者私下标注的 review/people.json。
    _, _, predict = ask_model.load_classifier(models, people=folder / "people.json")
    return version, predict


def serve(models: Path, folder: Path, pipe: Connection) -> None:
    """模型子进程只接触临时图片和推理环境。准备完成后才允许领取任务。"""
    from PIL import Image

    os.environ["HF_HUB_OFFLINE"] = "1"
    with pipe:
        try:
            version, predict = load(models, folder)
        except Exception:
            return
        pipe.send_bytes(b"ready")
        while True:
            try:
                kind = pipe.recv_bytes(4).decode("ascii")
            except EOFError:
                return
            path = folder / "picture"
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", Image.DecompressionBombWarning)
                    with Image.open(path, formats=[kind]) as image:
                        if getattr(image, "is_animated", False) or image.get_format_mimetype() == "image/apng":
                            raise ValueError
                        image.verify()
                result = suggestion(predict(path), version)
            except Exception:
                result = None
            pipe.send_bytes(json.dumps(result, ensure_ascii=False).encode())


def receive(pipe: Connection, timeout: int, heartbeat: Callable[[], None] | None = None) -> bytes:
    """长时间推理时报告在线状态。心跳不延长推理期限，也不领取另一张图片。"""
    start = time.monotonic()
    deadline = start + timeout
    next_beat = start + 12 if heartbeat else deadline
    while True:
        wait = max(0, min(deadline, next_beat) - time.monotonic())
        try:
            if pipe.poll(wait):
                return pipe.recv_bytes(16384)
        except (EOFError, OSError):
            break
        now = time.monotonic()
        if heartbeat is None or now >= deadline:
            break
        next_beat = now + 12
        if now + HEARTBEAT_TIMEOUT < deadline:
            with suppress(OSError, HTTPException):
                heartbeat()
    raise ModelUnavailable("模型未就绪或响应超时，请检查模型文件并运行 --prepare。")


@contextmanager
def local_model(models: Path):
    # spawn 从干净的解释器启动，避免 fork 把主进程中的凭据也复制过去。
    ctx = get_context("spawn")
    parent, child = ctx.Pipe()
    with parent, child, TemporaryDirectory() as tmp:
        folder = Path(tmp)
        process = ctx.Process(target=serve, args=(models, folder, child))
        process.start()
        child.close()

        def infer(job: Claim, heartbeat: Callable[[], None]) -> dict | None:
            if job.mime not in FORMATS or len(job.data) > LIMIT or sha256(job.data).hexdigest() != job.digest:
                return None
            path = folder / "picture"
            try:
                path.write_bytes(job.data)
                parent.send_bytes(FORMATS[job.mime].encode())
                return json.loads(receive(parent, 240, heartbeat))
            finally:
                path.unlink(missing_ok=True)

        try:
            if receive(parent, 300) != b"ready":
                raise WorkerError("模型启动失败。")
            yield infer, process
        finally:
            parent.close()
            process.join(timeout=3)
            if process.is_alive():
                process.kill()
                process.join()


def run(key: str, infer, is_alive: Callable[[], bool]) -> None:
    def check_model() -> None:
        if not is_alive():
            raise ModelUnavailable("模型进程已退出，已停止领取任务和发送心跳，请重启工作程序。")

    check_model()
    headers = {"Origin": ORIGIN, "X-Naiwa-Admin": "1", "CF-Access-Token": access_token(), "X-Naiwa-Model-Key": key}

    def heartbeat() -> None:
        check_model()
        post(headers, heartbeat=True)

    result = None
    print("模型已就绪，正在等待管理端任务。按 Ctrl+C 停止。", flush=True)
    while True:
        # 子进程退出后仍可用原租约回传已算好的结果，但不能再领图。
        if result is None:
            check_model()
        try:
            job = post(headers, result)
        except (OSError, HTTPException):
            # 回传中断时沿用同一份任务凭证重试，避免重新推理或覆盖新任务。
            print("管理端暂时不可用，5 秒后重试。", file=sys.stderr)
            time.sleep(5)
            continue
        if result is not None:
            result = None
        elif job is None:
            time.sleep(5)
        else:
            result = dict(digest=job.digest, lease=job.lease, suggestion=None)
            try:
                result["suggestion"] = infer(job, heartbeat)
            except (ModelUnavailable, OSError):
                # 设备故障时尽量立即释放本次任务。离线时由管理端按原期限回收。
                with suppress(OSError, HTTPException):
                    post(headers, result)
                check_model()
                raise
            del job


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, help="可信的 naiwa-yolo-model 仓库目录")
    parser.add_argument("--prepare", action="store_true", help="预先加载模型并缓存依赖，不连接管理端")
    args = parser.parse_args()
    key = os.environ.pop(KEY, "")
    models = args.models or Path(os.environ.get("NAIWA_YOLO_MODELS") or ask_model.PROJECT.parent / "naiwa-yolo-model")
    models = models.expanduser().resolve()
    try:
        if args.prepare:
            del key
            with TemporaryDirectory() as folder:
                load(models, Path(folder))
            print("审核模型已就绪。")
            return 0
        if not re.fullmatch("[0-9a-f]{64}", key):
            raise WorkerError(f"请在本机设置 {KEY}。")
        with local_model(models) as (infer, process):
            run(key, infer, process.is_alive)
    except KeyboardInterrupt:
        return 130
    except WorkerError as error:
        print(error, file=sys.stderr)
    except Exception:
        print("无法运行模型，请检查本地模型、依赖和运行环境。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
