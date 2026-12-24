from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.engine import Engine
from starlette.exceptions import HTTPException

from app.api.routes import router
from app.database import check_schema, database, storage_root
from app.schemas.archive import Error, Failure
from app.services.archive import InvalidCursor, MissingMeme


def create_app(root: Path | None = None, *, engine: Engine | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        app.state.root = (root or storage_root()).resolve()
        app.state.engine = engine or database()
        try:
            check_schema(app.state.engine)
            yield
        finally:
            app.state.engine.dispose()
            if hasattr(app.state, "temp_storage"):
                app.state.temp_storage.cleanup()

    app = FastAPI(
        title="奶蛙档案馆 API",
        version="1.0.0",
        description="PostgreSQL 图库。首次点赞设置匿名 Cookie，重启后保留点赞。",
        lifespan=lifespan,
        redoc_url=None,
    )
    app.state.root = root
    app.state.engine = engine  # Mock can seed its injected engine before startup.
    app.add_middleware(
        CORSMiddleware, allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
        allow_credentials=True, allow_methods=["GET", "PUT", "DELETE"],
        allow_headers=["Content-Type"], expose_headers=["Content-Disposition"],
    )

    @app.middleware("http")
    async def private_responses(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/v1/"):
            response.headers["Cache-Control"] = "private, no-store"
        return response

    def failure(status: int, code: str, message: str) -> JSONResponse:
        body = Failure(error=Error(code=code, message=message))
        return JSONResponse(body.model_dump(), status_code=status)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        field = ".".join(map(str, exc.errors()[0]["loc"]))
        return failure(422, "INVALID_ARGUMENT", f"参数不合法：{field}")

    @app.exception_handler(InvalidCursor)
    async def bad_cursor(request, exc):
        return failure(422, "INVALID_CURSOR", "游标无效，请从第一页重新加载")

    @app.exception_handler(MissingMeme)
    async def missing(request, exc):
        return failure(404, "NOT_FOUND", "找不到该奶蛙")

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        if exc.status_code == 405:
            result = failure(405, "METHOD_NOT_ALLOWED", "不支持该请求方法")
            result.headers.update(exc.headers or {})
            return result
        return failure(404, "NOT_FOUND", "找不到该接口")

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        return failure(500, "INTERNAL_ERROR", "服务暂时不可用")

    app.include_router(router)
    return app


app = create_app()
