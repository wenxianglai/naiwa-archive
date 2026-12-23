import argparse
import webbrowser

import uvicorn
from sqlalchemy import inspect

from admin.server import create_app
from app.database import database, storage_root


def main():
    parser = argparse.ArgumentParser(description="奶蛙档案馆 · Local Admin")
    parser.add_argument("--open", action="store_true", help="启动后打开默认浏览器")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    root = storage_root()
    if not (root / "archive.sqlite3").is_file() or not inspect(database(root)).has_table("memes"):
        parser.error("请先在 backend 目录运行 python -m alembic upgrade head")
    host = "127.0.0.1"

    class LocalServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets)
            if args.open and self.started:
                webbrowser.open(f"http://{host}:{args.port}/")

    print(f"本地图库：{root}", flush=True)
    LocalServer(uvicorn.Config(create_app(root), host=host, port=args.port,
                               proxy_headers=False, access_log=False)).run()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
