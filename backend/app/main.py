from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from app.api.accounts import router as account_routes
from app.services.accounts import AccountError, Throttle
from app.api.routes import router
from app.database import check_runtime_role, check_schema, database, setting, storage_root
from app.schemas.archive import Error, ErrorCode, Failure
from app.services.archive import InvalidCursor, MergedMeme, MissingMeme
from app.services.hybrid_search import HybridFinder, configured_finder


def create_app(root: Path | None = None, *, engine: Engine | None = None, demo: bool = False) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        app.state.root = (root or storage_root()).resolve()
        app.state.engine = engine or database()
        try:
            check_schema(app.state.engine)
            require_role = setting("NAIWA_REQUIRE_RUNTIME_ROLE", "0")
            if require_role not in {"0", "1"}:
                raise ValueError("NAIWA_REQUIRE_RUNTIME_ROLE 只能填 0 或 1")
            if require_role == "1":
                check_runtime_role(app.state.engine)
            yield
        finally:
            if isinstance(app.state.finder, HybridFinder):
                app.state.finder.model.close()
            app.state.engine.dispose()
            if hasattr(app.state, "temp_storage"):
                app.state.temp_storage.cleanup()

    app = FastAPI(
        title="奶蛙档案馆 API",
        version="1.3.0",
        description="PostgreSQL 图库。登录后可点赞或管理自己的账号。",
        lifespan=lifespan,
        redoc_url=None,
    )
    app.state.root = root
    app.state.engine = engine  # Mock can seed its injected engine before startup.
    app.state.throttle = Throttle()
    app.state.session_cookie = "naiwa_session"
    app.state.finder = configured_finder(demo=demo, local=demo or engine is None)
    default_origins = ",".join(f"http://{host}:{port}" for host in ("127.0.0.1", "localhost")
                               for port in (3000, 5173, 8000))
    origins = {s.strip() for s in setting("NAIWA_ORIGINS", default_origins).split(",") if s.strip()}
    if "*" in origins or "null" in origins:
        raise ValueError("NAIWA_ORIGINS 必须是明确的前端来源")
    # HTTPS may terminate before the request reaches the application.
    https_only = bool(origins) and all(origin.lower().startswith("https://") for origin in origins)
    app.state.secure_cookie = https_only or setting("NAIWA_SECURE_COOKIE") == "1"
    app.add_middleware(
        CORSMiddleware, allow_origins=sorted(origins), allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Content-Type"], expose_headers=["Content-Disposition", "Retry-After"],
    )

    @app.middleware("http")
    async def private_responses(request: Request, call_next):
        if not request.url.path.startswith("/api/v1/"):
            return await call_next(request)
        origin = request.headers.get("origin")
        # Write operations are JSON or non-simple HTTP methods. Reject cross-origin
        # browser forms even when they omit Content-Type or target login/logout.
        if request.method not in {"GET", "HEAD", "OPTIONS"} and (
            (origin is not None and origin not in origins) or
            (origin is None and request.headers.get("sec-fetch-site") == "cross-site")
        ):
            response = failure(403, "FORBIDDEN", "请求来源不允许")
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.exception_handler(AccountError)
    async def account_error(request, exc):
        response = failure(exc.status, exc.code, exc.message)
        if exc.status == 429:
            response.headers["Retry-After"] = "60"
        return response

    def failure(status: int, code: ErrorCode, message: str) -> JSONResponse:
        body = Failure(error=Error(code=code, message=message))
        return JSONResponse(body.model_dump(), status_code=status)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        issue = exc.errors()[0]
        # Unknown field names come from the caller and may contain private data.
        if issue["type"] == "extra_forbidden" or issue["loc"][:1] == ("body",):
            return failure(422, "INVALID_ARGUMENT", "请求参数不合法")
        field = ".".join(map(str, issue["loc"]))
        return failure(422, "INVALID_ARGUMENT", f"参数不合法：{field}")

    @app.exception_handler(InvalidCursor)
    async def bad_cursor(request, exc):
        return failure(422, "INVALID_CURSOR", "游标无效，请从第一页重新加载")

    @app.exception_handler(MergedMeme)
    async def merged(request, exc):
        if request.method == "GET":
            path = request.scope["route"].path.format(id=exc.target_id)
            query = request.url.query
            return RedirectResponse(path + ("?" + query if query else ""), status_code=307)
        return JSONResponse({"error": {"code": "MEME_MERGED", "target_id": exc.target_id,
                                       "message": "这张奶蛙已合并，请刷新后重新确认"}}, status_code=409)

    @app.exception_handler(MissingMeme)
    async def missing(request, exc):
        return failure(404, "NOT_FOUND", "找不到该奶蛙")

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        errors: dict[int, tuple[ErrorCode, str]] = {
            400: ("INVALID_ARGUMENT", "无法解析请求体，请使用 UTF-8 编码"),
            401: ("AUTH_REQUIRED", "请先登录"),
            403: ("FORBIDDEN", "请求不允许"),
            404: ("NOT_FOUND", "找不到该接口"),
            405: ("METHOD_NOT_ALLOWED", "不支持该请求方法"),
            429: ("RATE_LIMITED", "请求过于频繁"),
        }
        default: tuple[ErrorCode, str] = ("INTERNAL_ERROR", "服务暂时不可用") if exc.status_code >= 500 else ("INVALID_ARGUMENT", "请求参数不合法")
        result = failure(exc.status_code, *errors.get(exc.status_code, default))
        result.headers.update(exc.headers or {})
        return result

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request, exc):
        # Never serialize SQL, driver details or bound values in an API error.
        return failure(500, "INTERNAL_ERROR", "服务暂时不可用")

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        return failure(500, "INTERNAL_ERROR", "服务暂时不可用")

    app.include_router(router)
    app.include_router(account_routes)
    return app


app = create_app()
