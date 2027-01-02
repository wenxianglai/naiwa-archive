"""Read-only integration checks. Run from the repo root with .venv/bin/python scripts/check_dev.py."""
import os
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import time

import httpx

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
PORTS = (5173, 8000, 8765)


def listening(port):
    with socket.socket() as sock:
        return sock.connect_ex((HOST, port)) == 0


def get(port, path):
    return httpx.get(f"http://{HOST}:{port}{path}", trust_env=False, timeout=20).raise_for_status()


def wait_for(condition, seconds=25):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.15)
    raise TimeoutError("Timed out waiting for dev services")


def check(mode, ports):
    assert not any(map(listening, PORTS)), "Close existing dev servers first"
    with tempfile.TemporaryFile() as log:
        # 验证新用户的默认示例模式，不受本机 .env.local 的自动启动设置影响。
        env = {**os.environ, "NAIWA_PG_AUTOSTART": "0"} if mode == "dev" else None
        p = subprocess.Popen(["bun", "run", mode], cwd=ROOT, env=env, start_new_session=True,
                             stdout=log, stderr=log)
        try:
            def started():
                if p.poll() is not None:
                    raise RuntimeError(f"{mode} failed to start")
                return all(map(listening, ports)) and "已就绪".encode() in os.pread(log.fileno(), 65536, 0)

            # 首次启动真实图库时可能需要编译搜索索引。
            wait_for(started, 600 if mode in ("dev", "dev:real", "dev:all") else 60)
            assert not any(map(listening, set(PORTS) - set(ports)))
            if 5173 in ports:
                assert "text/html" in get(5173, "/").headers["content-type"]
                assert "javascript" in get(5173, "/src/main.tsx").headers["content-type"]
                spec = get(8000, "/openapi.json").json()["info"]
                description = spec["description"]
                assert ("本地 Mock" in description) == (mode == "dev:mock")
                assert ("示例图库" in description) == (mode == "dev:demo")
                if mode in ("dev", "dev:real", "dev:all"):
                    assert "PostgreSQL" in description
                path = "/api/v1/memes?limit=1"
                page = get(5173, path).json()
                assert page == get(8000, path).json()
                if page["data"]:
                    item = page["data"][0]
                    assert "name" in item and item["width"] > 0
                    assert get(5173, f"/api/v1/memes/{item['id']}/image?size=320").content
                if mode == "dev:mock":
                    assert page["total"] == 24
                if mode == "dev:demo":
                    assert page["total"] == 40
                print(mode, "API via Vite", page["total"], flush=True)
            if 8765 in ports:
                rows = get(8765, "/library").json()["items"]
                print(mode, "Admin", len(rows), flush=True)
                if 5173 in ports:
                    assert page["total"] == len(rows)
                    if rows:
                        assert all(rows[0][key] == value for key, value in item.items())
            if 8765 in ports:
                assert not get(8765, "/inbox/crawl").json()["running"], f"{mode} 启动时不应自动采集"
            os.killpg(p.pid, signal.SIGINT)
            p.wait(timeout=10)
            wait_for(lambda: not any(map(listening, PORTS)), 5)
            print(mode, "stopped", p.returncode, flush=True)
        except BaseException:
            log.seek(0)
            print(log.read().decode(errors="replace")[-1300:])
            raise
        finally:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGTERM)
                p.wait(timeout=10)


if __name__ == "__main__":
    if os.name != "posix":
        raise SystemExit("This process group test needs macOS or Linux.")
    for mode, ports in (("dev:all", PORTS), ("dev:mock", PORTS[:2]), ("dev:demo", PORTS[:2]), ("dev", PORTS[:2]),
                         ("dev:real", PORTS[:2]), ("admin", PORTS[2:])):
        check(mode, ports)
    with socket.socket() as occupied:
        occupied.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        occupied.bind((HOST, 8765))
        occupied.listen()
        conflict = subprocess.run(["bun", "run", "dev:all"], cwd=ROOT, timeout=10,
                                  capture_output=True, text=True)
        assert conflict.returncode and "8765" in conflict.stderr
        assert not any(map(listening, PORTS[:2]))
    print("Port conflict OK")
    failed = subprocess.run(["bun", "run", "dev:all"], cwd=ROOT, timeout=15, capture_output=True,
                            env={**os.environ, "NAIWA_DB_HOST": HOST, "NAIWA_DB_PORT": "1"})
    assert failed.returncode and not any(map(listening, PORTS))
    print("Unavailable PostgreSQL stops startup OK")
