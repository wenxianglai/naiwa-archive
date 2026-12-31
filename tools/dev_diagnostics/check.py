"""Offline checks for Naiwa's local startup paths. Run with Python 3.11+ -I -S."""

import argparse
import errno
from io import TextIOWrapper
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
ENTRIES = {
    "demo": ("frontend/demo/library.py", "frontend/demo/library.json", "frontend/demo/activity.json"),
    "mock": ("backend/app/mock.py", "backend/app/services/seed.json"),
    "postgres": ("backend/app/main.py", "backend/app/database.py", "backend/alembic.ini"),
}
OK, WARN, FAIL = "通过", "提示", "问题"


def system() -> str:
    if sys.platform == "linux":
        return "WSL" if os.getenv("WSL_INTEROP") or "microsoft" in os.uname().release.lower() else "Linux"
    return {"darwin": "macOS", "win32": "Windows"}.get(sys.platform, "其他系统")


def executable(name: str) -> Path | None:
    path = shutil.which(name)
    if not path:
        return None
    candidate = Path(path).absolute()
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if candidate.is_relative_to(ROOT) or resolved.is_relative_to(ROOT):
        return None
    return resolved


def version(name: str) -> tuple[int, ...]:
    """Run only a system tool's --version. No project cwd, preloads or raw output."""
    try:
        tool = executable(name)
        if not tool or (os.name == "nt" and tool.suffix.lower() != ".exe"):
            return ()
        if os.name != "nt":
            with tool.open("rb") as binary:
                if binary.read(2) == b"#!":  # Skip script wrappers and version managers.
                    return ()
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
        env["UV_OFFLINE"] = "1"
        proc = subprocess.run([str(tool), "--version"], cwd=tool.parent, env=env, timeout=4,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        match = re.fullmatch(rb"(?:v|uv )?(\d{1,4}\.\d{1,4}\.\d{1,4})(?: \([^\r\n]*\))?", proc.stdout.strip())
        if not proc.returncode and match:
            return tuple(map(int, match[1].split(b".")))
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ()


def display(number: tuple[int, ...]) -> str:
    return ".".join(map(str, number)) or "未找到或无法核对版本"


def runtimes(node, bun, uv):
    # Vite and @vitejs/plugin-react in frontend/package-lock.json.
    if not ((20, 19) <= node < (21,) or node >= (22, 12)):
        yield FAIL, f"Node.js {display(node)}。请使用 Node.js 24"
    elif node[0] != 24:
        yield WARN, f"Node.js {display(node)} 满足当前 Vite 要求，仓库 CI 使用 24"
    else:
        yield OK, f"Node.js {display(node)}"
    if executable("npm"):
        yield OK, "PATH 中有 npm"
    else:
        yield WARN if bun >= (1, 4) else FAIL, "未找到 npm，请核对 Node.js 安装"
    if bun >= (1, 4):
        yield OK, f"Bun {display(bun)}"
    else:
        yield WARN, f"Bun {display(bun)}。根目录快捷命令需要 1.4+，也可用 README 的双终端方式"
    yield OK if uv else WARN, f"uv {display(uv)}"


def read(relative: str) -> str:
    path = ROOT / relative
    if path.resolve() != path or not path.is_file():
        raise ValueError
    return path.read_text(encoding="utf-8")


def frontend():
    try:
        project = json.loads(read("frontend/package.json"))
        lock = json.loads(read("frontend/package-lock.json"))["packages"]
        problems = []
        total = 0
        for group in ("dependencies", "devDependencies"):
            if not isinstance(project[group], dict) or project[group] != lock[""][group]:
                return FAIL, "前端依赖声明和锁文件不一致，请核对 frontend/package-lock.json"
            for name in project[group]:
                if not re.fullmatch(r"(?:@[\w-]+/)?[\w-][\w.-]*", name):
                    raise ValueError
                total += 1
                package = f"node_modules/{name}"
                target = lock[package]["version"]
                try:
                    installed = json.loads(read(f"frontend/{package}/package.json"))["version"]
                except (OSError, ValueError, KeyError, TypeError, RuntimeError):
                    installed = None
                if not installed or installed != target:
                    problems.append(name)
        if not (ROOT / "frontend/node_modules/vite/bin/vite.js").is_file():
            problems.append("vite/bin/vite.js")
        if problems:
            return FAIL, f"前端缺失或版本不符 {', '.join(problems)}。请运行 npm ci --prefix frontend"
        return OK, f"{total} 项前端直接依赖与锁文件一致，已找到 Vite 入口"
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        return FAIL, "无法核对 frontend/package.json 和 package-lock.json，请检查文件格式"


def backend(windows: bool, uv_available: bool):
    pins = {}
    for line in read("backend/requirements.txt").splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        pin = re.fullmatch(r"([\w.-]+)(\[binary\])?==([\d.]+)", line)
        if not pin:
            return FAIL, "无法识别 backend/requirements.txt 中的版本约束，请人工核对"
        pins[pin[1]] = pin[3]
        if pin[2]:
            pins[pin[1] + "-binary"] = pin[3]
    if not pins:
        return FAIL, "backend/requirements.txt 缺少依赖"
    interpreter = ".venv/Scripts/python.exe" if windows else ".venv/bin/python"
    if not (ROOT / interpreter).is_file():
        if uv_available:
            return WARN, f"缺少 {interpreter}。可用 uv 准备 Python 3.11 和依赖，首次启动可能联网"
        return FAIL, f"缺少 {interpreter} 和可用的 uv，请按 README 准备 Python 3.11"
    if not re.search(r"(?m)^version(?:_info)?\s*=\s*3\.11(?:\.|$)", read(".venv/pyvenv.cfg")):
        return FAIL, ".venv 未标明 Python 3.11，请核对虚拟环境"
    site = ROOT / ".venv" / ("Lib" if windows else "lib/python3.11") / "site-packages"
    installed = {d.name.lower() for d in site.glob("*.dist-info") if (d / "METADATA").is_file()}
    problems = [name for name, v in pins.items()
                if f"{name.lower().replace('-', '_')}-{v}.dist-info" not in installed]
    if problems:
        return FAIL, f".venv 缺失或版本不符 {', '.join(problems)}。请核对 backend/requirements.txt"
    return OK, f".venv 标明 Python 3.11，找到 {len(pins)} 项匹配的发行包元数据"


def port_state(port: int) -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                # Vite/uvicorn can rebind after shutdown despite sockets in TIME_WAIT.
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", port))
        return "可绑定"
    except OSError as exc:
        return "已占用" if exc.errno == errno.EADDRINUSE else "无法绑定或权限受限"


def checks(mode: str, host: str, preview_ports: list[int] | None = None):
    node, bun, uv = map(version, ("node", "bun", "uv"))
    yield from runtimes(node, bun, uv)
    yield frontend()
    try:
        yield backend(host == "Windows", bool(uv))
    except (OSError, RuntimeError, ValueError):
        yield FAIL, "无法读取 backend/requirements.txt 或 .venv/pyvenv.cfg"
    entries = ENTRIES[mode]
    if preview_ports:
        if not executable("git"):
            yield FAIL, "临时预览需要 PATH 中有 Git"
        entries += ("tools/demo_preview/run.py", "tools/demo_preview/web.mjs")
    for path in entries:
        if not (ROOT / path).is_file():
            yield FAIL, f"缺少 {path}"
    for port, label in zip(preview_ports or (5173, 8000), ("Vite", "API")):
        state = port_state(port)
        yield OK if state == "可绑定" else FAIL, f"{label} 127.0.0.1:{port} {state}"
    if mode == "postgres":
        for tool in ("psql", "pg_dump", "pg_restore"):
            found = bool(executable(tool))
            yield OK if found else WARN, f"PATH 中{'有' if found else '未找到'} {tool}"
        admin = port_state(8765)
        yield OK if admin == "可绑定" else WARN, f"可选本机后台 127.0.0.1:8765 {admin}"
        yield WARN, f"默认数据库端口 127.0.0.1:5432 {port_state(5432)}。未验证服务、账号或迁移版本"
        if host == "WSL":
            found = bool(executable("node.exe"))
            state = "已找到" if found else "未找到"
            yield OK if found else WARN, f"Windows 数据库转接需要 node.exe，{state}。端口结果仅反映 WSL"


def main() -> int:
    parser = argparse.ArgumentParser(description="离线核对奶蛙开发依赖与本机默认端口，不启动应用或连接数据库。")
    parser.add_argument("--mode", choices=ENTRIES, default="demo", help="默认 demo，postgres 额外检查本机管理和数据库工具")
    parser.add_argument("--preview-ports", type=int, nargs=2, metavar=("WEB", "API"),
                        help="改查临时示例预览的端口，仅与 demo 搭配")
    args = parser.parse_args()
    mode, ports = args.mode, args.preview_ports
    if ports:
        web, api = ports
        if mode != "demo" or web == api or not all(1024 <= port <= 65535 for port in ports):
            parser.error("--preview-ports 仅供 demo 使用，请指定两个不同的端口（1024 到 65535）")
        try:
            blocked = read("tools/demo_preview/blocked_web_ports.txt").split()
        except (OSError, RuntimeError, ValueError):
            parser.error("无法读取 tools/demo_preview/blocked_web_ports.txt")
        if str(web) in blocked:
            alternative = 5184 if api != 5184 else 5185
            parser.error(f"浏览器会拦截网站端口 {web}，请改用其他端口，例如 --preview-ports {alternative} {api}")
    host = system()
    print(f"{host} · {mode} · 诊断解释器 Python {display(sys.version_info[:3])}")
    failed = False
    for status, message in checks(mode, host, ports):
        print(f"[{status}] {message}")
        failed |= status == FAIL
    return int(failed)


if __name__ == "__main__":
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")
    raise SystemExit(main())
