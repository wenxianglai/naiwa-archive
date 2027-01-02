import asyncio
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
from app.api.browser_security import allowed_origins, denied, protect
from app.services.accounts import AccountError, retry_avatar_cleanup
from app.api.routes import router
from app.database import check_runtime_role, check_schema, database, setting, storage_root
from app.schemas.archive import Error, ErrorCode, Failure
from app.services.archive import InvalidCursor, MergedMeme, MissingMeme
from app.services.explore_neighbors import ExploreIndex, explore_paths
from app.services.explore_dual import DualExploreIndex
from app.services.explore_features import feature_directory
from app.services.explore_rebuild import ExploreRebuild
from app.services.hybrid_search import HybridFinder, configured_finder
from app.services.previews import PreviewBatch
from app.services.rate_limits import REDIS_KEY_PREFIX, RedisThrottle


async def maintain_avatars(root: Path, engine: Engine, stop: asyncio.Event):
    while not stop.is_set():
        await asyncio.to_thread(retry_avatar_cleanup, root, engine)
        try:
            await asyncio.wait_for(stop.wait(), timeout=60)
        except TimeoutError:
            continue


def create_app(root: Path | None = None, *, engine: Engine | None = None, demo: bool = False,
               redis_url: str | None = None) -> FastAPI:
    if redis_url is None:
        redis_url = "" if demo else setting("NAIWA_REDIS_URL")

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
            if redis_url:
                app.state.redis_throttle = RedisThrottle(redis_url, setting("NAIWA_REDIS_KEY_PREFIX", REDIS_KEY_PREFIX))
            if app.state.explore_rebuild is not None:
                app.state.explore_rebuild.ensure(app.state.root)
            stop = asyncio.Event()
            worker = asyncio.create_task(maintain_avatars(app.state.root, app.state.engine, stop))
            try:
                yield
            finally:
                stop.set()
                await worker
        finally:
            if app.state.redis_throttle is not None:
                app.state.redis_throttle.close()
                app.state.redis_throttle = None
            if isinstance(app.state.finder, HybridFinder):
                app.state.finder.model.close()
            app.state.engine.dispose()
            if hasattr(app.state, "temp_storage"):
                app.state.temp_storage.cleanup()

    origins = allowed_origins()
    public = all(origin.startswith("https://") for origin in origins)
    app = FastAPI(
        openapi_url=None if public else "/openapi.json",
        title="奶蛙档案馆 API",
        version="1.3.0",
        description="PostgreSQL 图库。登录后可点赞或管理自己的账号。",
        lifespan=lifespan,
        redoc_url=None,
    )
    app.state.root = root
    app.state.engine = engine  # Mock can seed its injected engine before startup.
    app.state.redis_throttle = None
    paths = None if demo or engine is not None else explore_paths()
    dual = feature_directory() if paths else None
    if dual:
        app.state.explore_index = DualExploreIndex(dual)
        app.state.explore_rebuild = None
    else:
        app.state.explore_index = ExploreIndex(*paths) if paths else None
        app.state.explore_rebuild = ExploreRebuild(*paths) if paths else None
    app.state.previews = PreviewBatch()
    app.state.session_cookie = "naiwa_session"
    app.state.finder = configured_finder(demo=demo, local=demo or engine is None)
    app.state.allow_custom_avatar = setting("NAIWA_ALLOW_CUSTOM_AVATAR") == "1"
    app.state.secure_cookie = public or setting("NAIWA_SECURE_COOKIE") == "1"
    app.add_middleware(
        CORSMiddleware, allow_origins=sorted(origins), allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Content-Type"], expose_headers=["Content-Disposition", "Retry-After"],
    )

    @app.middleware("http")
    async def browser_security(request: Request, call_next):
        # Run before CORS so even preflight requests must use the correct transport.
        path = request.scope["path"]
        prefix = request.scope.get("root_path", "").rstrip("/")
        if prefix and path.startswith(prefix + "/"):
            path = path[len(prefix):]
        if demo and (path == "/admin" or path.startswith("/admin/")):
            return await call_next(request)  # Mounted Local Admin has its own policy.
        reason = denied(request, origins, public)
        if reason:
            response = failure(403, "FORBIDDEN", reason)
        else:
            response = await call_next(request)
        return protect(response, public_https=public and request.scope["scheme"] == "https",
                       docs=not public and path in {"/docs", "/docs/oauth2-redirect"})

    @app.exception_handler(AccountError)
    async def account_error(request, exc):
        return failure(exc.status, exc.code, exc.message)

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
        # Starlette handles uncaught exceptions outside the user middleware stack.
        return protect(failure(500, "INTERNAL_ERROR", "服务暂时不可用"),
                       public_https=public and request.scope["scheme"] == "https")

    app.include_router(router)
    app.include_router(account_routes)
    return app


app = create_app()
