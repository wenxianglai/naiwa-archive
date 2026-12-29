"""在本机用 HTTPS 同源运行打包后的网站和真实图库 API。"""
import os
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.database import PROJECT

HOST = "127.0.0.1"
PORT = 8443
ORIGIN = f"https://{HOST}:{PORT}"


def mount_website(app: FastAPI, dist: Path) -> None:
    index = dist / "index.html"
    if not index.is_file():
        raise RuntimeError("请先在 frontend 目录运行 npm run build")
    for folder in ("assets", "images", "video"):
        app.mount(f"/{folder}", StaticFiles(directory=dist / folder))

    @app.middleware("http")
    async def local_site(request: Request, call_next):
        if request.headers.getlist("host") != [f"{HOST}:{PORT}"] or request.url.scheme != "https":
            return Response(status_code=403)
        if request.url.path in {"/docs", "/docs/oauth2-redirect", "/openapi.json"}:
            return Response(status_code=404)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "base-uri 'none'; object-src 'none'; frame-ancestors 'none'; "
            "form-action 'self'; connect-src 'self'"
        )
        return response

    def page():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    for name in ("index", "explore", "categories", "ranking", "picture/{code}", "user/{id}", "profile", "login", "signup"):
        path = "/" if name == "index" else f"/{name}"
        app.add_api_route(path, page, include_in_schema=False)
        if "{" not in name:
            app.add_api_route(f"/{name}.html", page, include_in_schema=False)


def main() -> None:
    folder = Path(os.environ["LOCALAPPDATA"]) / "NaiwaArchive" / "https-8443"
    cert, key = folder / "site.pem", folder / "site.key"
    if not cert.is_file() or not key.is_file():
        raise SystemExit(f"缺少本机证书或私钥，请检查 {folder}")
    os.environ["NAIWA_ORIGINS"] = ORIGIN
    os.environ["NAIWA_SECURE_COOKIE"] = "1"
    from app.main import app

    mount_website(app, PROJECT / "frontend" / "dist")
    print(f"本机 HTTPS · 真实图库，修改会永久保存 · {ORIGIN}", flush=True)
    uvicorn.run(app, host=HOST, port=PORT, ssl_certfile=cert, ssl_keyfile=key,
                ssl_ciphers="ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384",
                proxy_headers=False, access_log=False, server_header=False)


if __name__ == "__main__":
    main()
