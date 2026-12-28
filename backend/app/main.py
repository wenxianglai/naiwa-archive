import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.engine import Engine
from starlette.exceptions import HTTPException

from app.api.accounts import router as account_routes
from app.api.routes import router
from app.database import PROJECT, check_schema, database, setting, storage_root
from app.schemas.archive import Error, ErrorCode, Failure
from app.services.accounts import AccountError, retry_avatar_cleanup
from app.services.archive import InvalidCursor, MergedMeme, MissingMeme
from app.services.finder import Finder
from app.services.hybrid_search import HybridFinder, local_finder


LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def allowed_origins() -> set[str]:
    default = ",".join(f"http://{host}:{port}" for host in ("127.0.0.1", "localhost")
                       for port in (3000, 5173, 8000))
    origins = {value.strip() for value in setting("NAIWA_ORIGINS", default).split(",")}
    schemes = set()
    for value in origins:
        origin = urlsplit(value)
        schemes.add(origin.scheme)
        if (not origin.hostname or "*" in value or "@" in value or origin.port == 0
                or value != f"{origin.scheme}://{origin.netloc}"
                or not (origin.scheme == "https" or origin.scheme == "http" and origin.hostname in LOOPBACK)):
            raise ValueError("NAIWA_ORIGINS 只接受完整的 HTTPS 来源或本机 HTTP 来源")
    if len(schemes) > 1:
        raise ValueError("NAIWA_ORIGINS 不能混用 HTTP 和 HTTPS 来源")
    return origins


def trusted_write(request: Request, origins: set[str]) -> bool:
    sources = request.headers.getlist("origin")
    if sources:
        return len(sources) == 1 and sources[0] in origins
    return not request.app.state.public and request.headers.get("sec-fetch-site") in {None, "same-origin"}


async def maintain_avatars(root: Path, engine: Engine, stop: asyncio.Event):
    while not stop.is_set():
        await asyncio.to_thread(retry_avatar_cleanup, root, engine)
        try:
            await asyncio.wait_for(stop.wait(), timeout=60)
        except TimeoutError:
            continue


def create_app(root: Path | None = None, *, engine: Engine | None = None, demo: bool = False) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        app.state.root = (root or storage_root()).resolve()
        app.state.engine = engine or database()
        try:
            check_schema(app.state.engine)
            stop = asyncio.Event()
            worker = asyncio.create_task(maintain_avatars(app.state.root, app.state.engine, stop))
            try:
                yield
            finally:
                stop.set()
                await worker
        finally:
            if isinstance(app.state.finder, HybridFinder):
                app.state.finder.model.close()
            app.state.engine.dispose()
            if hasattr(app.state, "temp_storage"):
                app.state.temp_storage.cleanup()

    app = FastAPI(
        title="奶蛙档案馆 API",
        version="1.2.0",
        description="PostgreSQL 图库。登录后可点赞或管理自己的账号。",
        lifespan=lifespan,
        redoc_url=None,
    )
    app.state.root = root
    app.state.engine = engine  # Mock can seed its injected engine before startup.
    app.state.finder = Finder(setting("NAIWA_SEARCH_URL"))
    app.state.session_cookie = "naiwa_session"
    # 注入的测试库和 Mock 不加载开发机的本地索引。
    if not app.state.finder.url and (demo or engine is None):
        models = setting("NAIWA_SEARCH_MODELS") or (".naiwa-search" if demo else "")
        if models:
            index = PROJECT / Path(models).expanduser() / "review" / ("demo.pt" if demo else "search_index.pt")
            if index.with_suffix(".json").is_file():
                python = setting("NAIWA_SEARCH_PYTHON") or setting("NAIWA_DEV_PYTHON") or "python"
                app.state.finder = local_finder(index, python)
    origins = allowed_origins()
    public = all(origin.startswith("https://") for origin in origins)
    app.state.public = public
    app.state.secure_cookie = public or setting("NAIWA_SECURE_COOKIE") == "1"

    @app.middleware("http")
    async def private_responses(request: Request, call_next):
        path = request.scope["path"]
        root_path = request.scope.get("root_path", "")
        if root_path and path.startswith(root_path + "/"):
            path = path[len(root_path):]
        if not path.startswith("/api/v1/"):
            return await call_next(request)
        write = request.method not in {"GET", "HEAD", "OPTIONS"}
        local = request.url.hostname in LOOPBACK and request.client and request.client.host in LOOPBACK
        body = path.startswith(("/api/v1/auth/", "/api/v1/me/")) or path == "/api/v1/me"
        types = request.headers.getlist("content-type")
        if public and request.url.scheme != "https":
            response = failure(403, "FORBIDDEN", "请使用 HTTPS")
        elif not public and not local:
            response = failure(403, "FORBIDDEN", "开发模式仅限本机访问")
        elif write and not trusted_write(request, origins):
            response = failure(403, "FORBIDDEN", "请求来源不允许")
        elif write and path == "/api/v1/me/avatar":
            if len(types) != 1 or types[0].partition(";")[0].strip().lower() != "application/octet-stream":
                response = failure(415, "INVALID_ARGUMENT", "请使用 application/octet-stream")
            else:
                response = await call_next(request)
                if response.status_code == 413 and response.headers.get("content-type", "").startswith("text/plain"):
                    response = failure(413, "INVALID_ARGUMENT", "头像图片不能超过 5 MB")
        elif (write and body and path != "/api/v1/auth/logout"
              and (len(types) != 1 or types[0].partition(";")[0].strip().lower() != "application/json")):
            response = failure(415, "INVALID_ARGUMENT", "请使用 application/json")
        else:
            response = await call_next(request)
            if response.status_code == 413 and response.headers.get("content-type", "").startswith("text/plain"):
                response = failure(413, "INVALID_ARGUMENT", "请求体过大")
        response.headers["Cache-Control"] = "private, no-store"
        return response

    app.add_middleware(
        CORSMiddleware, allow_origins=sorted(origins), allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Content-Type"], expose_headers=["Content-Disposition", "Retry-After"],
    )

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
        if exc.errors()[0]["loc"][0] == "body":
            return failure(422, "INVALID_ARGUMENT", "请求体参数不合法")
        field = ".".join(map(str, exc.errors()[0]["loc"]))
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

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        return failure(500, "INTERNAL_ERROR", "服务暂时不可用")

    app.include_router(router)
    app.include_router(account_routes)
    return app


app = create_app()
