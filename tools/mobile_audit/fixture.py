"""只在本次临时目录构建网站，同源托管 production 静态文件和示例 API。"""

import os
import re
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory


def build(root: Path, folder: Path, env: dict[str, str]) -> None:
    # 防止 Vite 的 glob、publicDir 或环境文件把本机生成的索引和私有资源带入构建。
    sources = subprocess.check_output([
        "git", "ls-files", "-z", "--", "frontend/package.json", "frontend/tsconfig.json",
        "frontend/vite.config.ts", "frontend/index.html", "frontend/naiwa.ts", "frontend/demo/comments.json",
        *(f"frontend/src/*.{ext}" for ext in ("ts", "tsx", "css", "svg", "webp")),
        "frontend/public/images/*.svg", "frontend/public/images/*.webp", "frontend/public/video/*.mp4",
    ], cwd=root)
    for name in sources.split(b"\0"):
        if not name:
            continue
        source = root / os.fsdecode(name)
        if source.resolve() != source:
            raise ValueError("示例网站不接受符号链接")
        target = folder / source.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    web = folder / "frontend"
    subprocess.run([
        "node", "--input-type=module", "-e",
        # Windows 用目录联接，无需创建 symlink 的权限。构建和清理都不写入模块目录。
        ("import {symlinkSync} from 'node:fs'; symlinkSync(process.argv[1],'node_modules','junction');"
        "const {build}=await import('vite'); await build({envDir:false,configLoader:'runner',logLevel:'error'})"),
        root / "frontend/node_modules",
    ], cwd=web, env=env, check=True)


@contextmanager
def fixture() -> Iterator[tuple[Path, int]]:
    from tools.demo_preview import run as demo

    with TemporaryDirectory(prefix="naiwa-mobile-") as tmp:
        folder = Path(tmp).resolve()
        demo.stage(folder)
        env = demo.environment(folder, 0)
        build(demo.ROOT, folder, env)
        with demo.process(sys.executable, "-I", "-B", Path(__file__).resolve(), cwd=folder, env=env) as child:
            children = {"示例图库": child}
            deadline = time.monotonic() + 90
            # 先由子进程占住系统分配的端口，再公布给父进程，避免探测或连接已有服务。
            while not (folder / "port").exists():
                demo.running(children)
                if time.monotonic() > deadline:
                    raise RuntimeError("等待示例端口超时")
                time.sleep(0.1)
            port = int((folder / "port").read_text())
            demo.wait_for(children, port, "/explore")
            demo.check_gallery(port, folder)
            yield folder, port
            demo.running(children)


def serve() -> None:
    import uvicorn
    from starlette.responses import FileResponse, Response

    blocked = Path(__file__).resolve().parents[1] / "demo_preview/blocked_web_ports.txt"
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
        if str(port) in blocked.read_text().split():
            raise RuntimeError("浏览器禁用此临时端口，请重试")
        os.environ["NAIWA_ORIGINS"] = f"http://127.0.0.1:{port}"
        sys.path.insert(0, str(Path("frontend/demo").resolve()))
        app = import_module("library").create_demo_app()
        dist = Path("frontend/dist")
        files = {"/" + p.relative_to(dist).as_posix(): p for p in dist.rglob("*") if p.is_file()}
        files["/explore"] = dist / "index.html"
        cache = dict(re.findall(r"(?m)^(/\S+)\n  Cache-Control: (.+)$", (dist / "_headers").read_text()))

        @app.middleware("http")
        async def website(request, call_next):
            path = request.url.path
            if request.method == "GET":
                if path == "/admin/status" or path.startswith("/api/v1/"):
                    return await call_next(request)
                if path in files:
                    headers = {"Cache-Control": cache[path]} if path in cache else {}
                    return FileResponse(files[path], headers=headers)
            return Response(status_code=404)

        Path("port.tmp").write_text(str(port))
        Path("port.tmp").rename("port")
        config = uvicorn.Config(app, proxy_headers=False, access_log=False, log_level="warning")
        uvicorn.Server(config).run(sockets=[listener])


if __name__ == "__main__":
    if not Path.cwd().name.startswith("naiwa-mobile-") or str(Path.cwd()) != os.getenv("TMPDIR"):
        sys.exit("请从仓库根目录运行 python -m tools.mobile_audit.run")
    serve()
