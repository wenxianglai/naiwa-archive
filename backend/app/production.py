"""仅 Railway 入口信任通过密钥校验的 Worker。"""
from ipaddress import ip_address
import json
import os
import re
from secrets import compare_digest
from time import monotonic

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.database import database_url
from app.api.browser_security import allowed_origins

SITE = "https://naiwa-archive.com"
PUBLIC = re.compile(r"/api/v1/(?:memes(?:/[1-9][0-9]*(?:/related)?)?|users/[1-9][0-9]*|tags|series|categories)")
CHALLENGE = {"/api/v1/auth/register", "/api/v1/auth/login", "/api/v1/auth/reset-password"}


def revision(engine: Engine) -> str:
    with engine.connect() as conn:
        conn.execution_options(isolation_level="AUTOCOMMIT")
        return conn.exec_driver_sql("SELECT version FROM naiwa_ops.revision WHERE singleton").scalar_one().hex


def configure_edge(app: FastAPI, secret: str) -> None:
    app.state.r2 = True

    async def dispatch(request: Request, call_next):
        path = request.scope["path"]
        if path in {"/healthz", "/readyz"} and request.method == "GET":
            if path == "/readyz":
                try:
                    state = request.app.state
                    await run_in_threadpool(revision, state.engine)
                    if state.redis_throttle is not None:
                        await run_in_threadpool(state.redis_throttle.ping)
                except (SQLAlchemyError, RedisError):
                    return JSONResponse({"ok": False}, status_code=503)
            return JSONResponse({"ok": True})
        headers = request.headers
        denied = JSONResponse({"error": {"code": "FORBIDDEN", "message": "请求不允许"}}, status_code=403)
        if not path.startswith("/api/v1/") or not compare_digest(
                headers.get("x-naiwa-origin", "").encode(), secret.encode()):
            return denied
        try:
            peer = ip_address(headers.get("x-naiwa-ip", ""))
        except ValueError:
            return denied
        request.scope.update(scheme="https", client=(str(peer), 0))
        if path in CHALLENGE and request.method == "POST" and headers.get("x-naiwa-verified") != "1":
            return denied
        if (request.method != "GET" or not PUBLIC.fullmatch(path) or headers.get("x-naiwa-public") != "1"
                or "cookie" in headers or "authorization" in headers):
            return await call_next(request)

        # 先读版本，再执行查询。并发写入只会让回复提前过期。
        version = await run_in_threadpool(revision, request.app.state.engine)
        if headers.get("x-naiwa-revision") == version:
            return Response(status_code=304)
        request.state.public_revision = version
        return await call_next(request)

    @app.middleware("http")
    async def edge(request: Request, call_next):
        start = monotonic()
        status = 500
        try:
            response = await dispatch(request, call_next)
            status = response.status_code
            version = getattr(request.state, "public_revision", None)
            if version and status == 200 and "set-cookie" not in response.headers:
                response.headers["X-Naiwa-Revision"] = version
            response.headers["Cache-Control"] = (
                "no-cache" if "x-naiwa-revision" in response.headers else "private, no-store"
            )
            return response
        except Exception as exc:
            print(json.dumps({"event": "error", "type": type(exc).__name__}), flush=True)
            return JSONResponse({"error": {"code": "INTERNAL_ERROR", "message": "服务暂时不可用"}},
                                status_code=500, headers={"Cache-Control": "no-store"})
        finally:
            print(json.dumps({"event": "http", "route": getattr(request.scope.get("route"), "path", None),
                              "method": request.method, "status": status,
                              "ms": round((monotonic() - start) * 1000)}), flush=True)


def create_production() -> FastAPI:
    from app.main import create_app

    key = os.environ.get("NAIWA_ORIGIN_SECRET", "")
    if not re.fullmatch("[A-Za-z0-9_-]{32,128}", key) or allowed_origins() != {SITE}:
        raise ValueError("请配置正式域名和独立的 Worker 密钥")
    url = database_url()
    if (os.environ.get("NAIWA_PRODUCTION") != "1" or url.query.get("sslmode") != "verify-full"
            or not url.password or (url.username or "").split(".")[0] != "naiwa_api"):
        raise ValueError("生产环境必须使用 naiwa_api 账号并验证数据库证书")
    app = create_app()
    configure_edge(app, key)
    return app
