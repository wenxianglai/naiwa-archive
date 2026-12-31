"""在回环地址启动示例图库。用仓库的 .venv 运行，见同目录 README。"""
import argparse
from contextlib import contextmanager, ExitStack
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HOST = "127.0.0.1"


def stage(folder: Path) -> None:
    # library.py 和 database.py 根据源码位置查找 inbox 和 .env。临时副本只带示例所需的文件。
    paths = subprocess.check_output([
        "git", "ls-files", "-z", "--",
        "backend/app/*.py", "backend/admin/*.py", "backend/scripts/*.py",
        "frontend/demo/library.py", "frontend/demo/library.json", "frontend/demo/activity.json",
        "frontend/demo/faces/*.webp", "frontend/public/images/naiwa-*.webp",
    ], cwd=ROOT)
    for raw in paths.split(b"\0"):
        if not raw:
            continue
        path = Path(os.fsdecode(raw))
        source = ROOT / path
        if source.resolve() != source:
            raise ValueError(f"示例文件不能是符号链接：{path}")
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def environment(folder: Path, web_port: int) -> dict[str, str]:
    keep = ("PATH", "SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "LANG", "LC_ALL")
    return {
        **{key: os.environ[key] for key in keep if key in os.environ},
        "TMPDIR": str(folder), "TEMP": str(folder), "TMP": str(folder),
        "NAIWA_YOLO_MODELS": str(folder / "models"),
        "NAIWA_ORIGINS": f"http://{HOST}:{web_port}", "VITE_NAIWA_DATA": "demo",
    }


@contextmanager
def process(*cmd, cwd, env):
    child = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                             start_new_session=os.name == "posix")
    try:
        yield child
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def get(port: int, path: str) -> bytes:
    connection = HTTPConnection(HOST, port, timeout=3)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"{port}{path} 返回 HTTP {response.status}")
        return response.read()
    finally:
        connection.close()


def running(children):
    for label, child in children.items():
        if child.poll() is not None:
            raise RuntimeError(f"{label} 提前退出，退出码 {child.returncode}")


def wait_for(children, port: int, path: str) -> None:
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        running(children)
        try:
            get(port, path)
            return
        except (OSError, HTTPException):
            time.sleep(0.15)
    raise RuntimeError(f"等待 {port}{path} 超时")


def check_gallery(port: int, folder: Path) -> int:
    status = json.loads(get(port, "/admin/status"))
    if (not isinstance(status, dict) or status.get("temporary") is not True or status.get("waiting") != 0
            or not isinstance(status.get("storage"), str) or Path(status["storage"]).parent != folder):
        raise RuntimeError("代理没有连接到本次启动的临时图库")
    page = json.loads(get(port, "/api/v1/memes?limit=1"))
    source = json.loads((folder / "frontend/demo/library.json").read_bytes())
    if (not isinstance(page, dict) or not isinstance(page.get("data"), list) or not page["data"]
            or page.get("total") != len(source["pictures"])):
        raise RuntimeError("示例图片数量与 library.json 不符")
    first = page["data"][0]
    if not isinstance(first, dict) or not isinstance(first.get("id"), int):
        raise RuntimeError("第一张示例图片缺少编号")
    image = get(port, f"/api/v1/memes/{first['id']}/image?size=320")
    if not image.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")):
        raise RuntimeError("缩略图格式不正确")
    return page["total"]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web-port", type=int, default=5173, help="网站端口，默认 5173")
    parser.add_argument("--api-port", type=int, default=8100, help="示例 API 端口，默认 8100")
    parser.add_argument("--check", action="store_true", help="通过 HTTP 验证示例图库后关闭两个服务，不启动浏览器")
    args = parser.parse_args(argv)
    web, api = args.web_port, args.api_port
    if web == api:
        parser.error("网站和 API 需要不同的端口")
    if not all(1024 <= port <= 65535 for port in (web, api)):
        parser.error("端口范围是 1024 到 65535")
    # 浏览器只访问网站，API 由 Vite 代理。
    if str(web) in (HERE / "blocked_web_ports.txt").read_text(encoding="ascii").split():
        alternative = 5184 if api != 5184 else 5185
        parser.error(f"浏览器会拦截网站端口 {web}，请改用其他端口，例如 --web-port {alternative}")
    for port in (web, api):
        try:
            with socket.create_server((HOST, port)):
                pass
        except OSError:
            parser.error(f"{HOST}:{port} 不可用，请指定其他端口")

    with TemporaryDirectory(prefix="naiwa-preview-") as tmp, ExitStack() as stack:
        folder = Path(tmp).resolve()
        stage(folder)
        env = environment(folder, web)
        children = {"API": stack.enter_context(process(
            sys.executable, "-I", "-B", "-m", "uvicorn", "library:create_demo_app",
            "--factory", "--app-dir", "frontend/demo", "--host", HOST, "--port", str(api),
            "--no-proxy-headers", "--log-level", "warning", cwd=folder, env=env,
        ))}
        wait_for(children, api, "/openapi.json")
        children["Vite"] = stack.enter_context(process(
            "node", HERE / "web.mjs", str(web), str(api), folder / "node_modules/.vite",
            cwd=ROOT / "frontend", env=env,
        ))
        wait_for(children, web, "/")
        total = check_gallery(web, folder)
        running(children)
        print(f"示例图库共 {total} 张，缩略图和临时后台已就绪。", flush=True)
        if not args.check:
            print(f"浏览 http://{HOST}:{web}/ ，按 Ctrl+C 关闭。", flush=True)
            while True:
                running(children)
                time.sleep(0.5)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, ValueError, RuntimeError, HTTPException, subprocess.CalledProcessError) as exc:
        sys.exit(f"启动失败：{exc}")
