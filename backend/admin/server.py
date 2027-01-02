"""Loopback-only management API, deliberately separate from the public ASGI app."""
import asyncio
from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path
from typing import NotRequired, TypedDict

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, joinedload, raiseload
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.database import PROJECT, begin_request, check_schema, database
from admin import category_merge, checks, dashboard, duplicates, merges, restore, search_debug
from admin import inbox as inbox_routes
from admin.analysis import Analyzer
from admin.auto_review import AutoReview
from admin.light_review import LightReview
from admin.manage import describe, routes as manage_routes
from admin.uploads import archive_upload
from app.light_models import light_models
from app.services.archive import ordered_tags
from app.services.labels import set_labels
from app.models import ArchiveItem
from app.schemas.archive import Size
from app.services.gif import check_cover_file, is_gif
from app.services.ingest import Metadata, decode_archive, ingest, lock_writes, matches_image
from app.services.previews import PreviewBatch

# The pages are React files in frontend/src/admin/. `npm run build:admin` writes them here.
PAGES = Path(__file__).parent / "dist"


class Library(TypedDict):
    items: list[dict[str, object]]
    trash: list[dict[str, object]]
    storage: NotRequired[str]


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    digest: str
    previous: Metadata
    metadata: Metadata


def _admin_images(engine: Engine, ids: set[int]) -> dict[int, ArchiveItem]:
    with Session(engine) as db:
        rows = db.scalars(
            select(ArchiveItem).options(raiseload("*"))
            .where(ArchiveItem.id.in_(ids), ArchiveItem.merged_into_id.is_(None))
        )
        return {row.id: row for row in rows}


def create_app(root: Path, *, engine: Engine | None = None, inbox: Path | None = None,
               duplicate_review: bool = True, search_diagnostics: bool = False, cloud: bool = False,
               demo: bool = False) -> FastAPI:
    engine = engine or database()
    inbox = inbox or (PROJECT / "inbox")

    analyzer = Analyzer(root, inbox)
    models = None if cloud else light_models()
    auto_review: AutoReview | LightReview
    if models:
        auto_review = LightReview(root, inbox, models, engine)
    else:
        auto_review = AutoReview(root, inbox, engine, analyzer)
    duplicate_jobs = duplicates.Jobs(root, engine)

    @asynccontextmanager
    async def lifespan(app):
        try:
            check_schema(engine)
            if not cloud:
                auto_review.start()
            yield
        finally:
            auto_review.close()
            analyzer.close()
            duplicate_jobs.close()
            engine.dispose()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        # Never accept a form post or a request initiated by a different website.
        if request.method not in ("GET", "HEAD"):
            origin = request.headers.get("origin")
            # The base URL of a mounted app ends in its path, which an Origin header never has.
            own = f"{request.base_url.scheme}://{request.base_url.netloc}"
            if request.headers.get("x-naiwa-admin") != "1" or (origin and origin != own):
                return JSONResponse({"detail": "仅限本机管理页面操作"}, 403)
            # 旧版图片页直接发布。即使在挂载的管理端也应要求刷新后重新送审。
            if cloud and request.url.path.removeprefix(request.scope.get("root_path", "")) == "/import":
                return JSONResponse({"detail": "请刷新后台，把新图片加入待审队列后再通过"}, 409)
        result = await call_next(request)
        result.headers.update({
            "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
            "Cross-Origin-Resource-Policy": "same-origin",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        })
        return result

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    if search_diagnostics:
        app.include_router(search_debug.routes(root, engine))
    if duplicate_review:
        app.include_router(merges.routes(root, engine))
        app.include_router(duplicates.routes(duplicate_jobs))
    review = inbox_routes.ReviewState(inbox)
    app.include_router(manage_routes(root, engine, replacing=review.replacing, demo=demo))
    app.include_router(category_merge.routes(engine))
    app.include_router(dashboard.routes(root, engine, inbox, cloud=cloud))
    app.include_router(checks.routes(root, engine, inbox, analyzer.models, cloud=cloud))
    app.include_router(inbox_routes.routes(root, engine, review, approve=ingest,
                                           analyzer=None if cloud else analyzer, cloud=cloud))

    @app.get("/library")
    def library():
        data: Library
        with Session(engine) as db:
            begin_request(db, write=False)
            rows = db.execute(
                select(ArchiveItem, ordered_tags(db)).options(joinedload(ArchiveItem.collection), raiseload("*"))
                .where(ArchiveItem.merged_into_id.is_(None), ArchiveItem.review_pending.is_(False))
                .order_by(ArchiveItem.id.desc())
                .execution_options(yield_per=500)
            )
            data = {"items": [], "trash": []}
            for row, tags in rows:
                data["trash" if row.deleted_at else "items"].append(describe(row, tags or []))
            return data

    previews = PreviewBatch(_admin_images)
    image_slots = asyncio.Semaphore(3)

    def read_image(row: ArchiveItem, size: Size) -> FileResponse:
        path = root / row.media_key(size)
        if row.extension == "gif" and size != "original" and not check_cover_file(path, row.width, row.height, int(size)):
            raise HTTPException(404, "图片封面缺失或格式不符")
        if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
            raise HTTPException(404, "图片文件缺失")
        return FileResponse(path, media_type=row.media_file(size).mime)

    @app.get("/library/{item_id}/image")
    async def image(item_id: int, size: Size = "original", v: str | None = None):
        row = await previews.get(engine, item_id)
        if row is None:
            raise HTTPException(404, "找不到这条档案")
        # Admin already sends the file digest. Do not serve a replacement under
        # the previous file's URL while a review or repair preview is open.
        if v is not None and v != row.sha256:
            raise HTTPException(409, "图片已更换，请刷新后重试")
        async with image_slots:
            return await run_in_threadpool(read_image, row, size)

    @app.post("/library/{item_id}/restore")
    def restore_picture(item_id: int, digest: str):
        if cloud:
            raise HTTPException(403, "云端不运行修复模型")
        with Session(engine) as db:
            row = db.get(ArchiveItem, item_id)
            if row is None or row.merged_into_id is not None or row.deleted_at is not None:
                raise HTTPException(404, "找不到这条档案")
            if row.extension == "gif":
                raise HTTPException(422, "GIF 不支持自动修复，可手动替换原图")
            if not (root / row.media_key("original")).resolve().is_relative_to(root.resolve()):
                raise HTTPException(404, "图片文件缺失")
            raw = checks.read_original(root, row) if row.sha256 == digest else None
            if raw is None:
                raise HTTPException(409, "图片已改变或缺失，请刷新后重试")
        return restore.preview(root, raw)

    @app.get("/restored/{digest}/{restored}")
    def restored_image(digest: str, restored: str):
        return Response(restore.read_preview(root, digest, restored), media_type="image/png")

    @app.put("/library/{item_id}")
    def edit(item_id: int, change: Edit):
        with Session(engine) as db, db.begin():
            lock_writes(db)
            row = db.get(ArchiveItem, item_id, with_for_update=True)
            if row is None or row.merged_into_id is not None or row.deleted_at is not None:
                raise HTTPException(404, "这条档案已不存在")
            # A legacy editor can still save tags without overwriting a newer name.
            fields = change.metadata.model_fields_set
            editing_name = "name" in fields
            if (row.sha256 != change.digest or row.tag != change.previous.tag or row.series != change.previous.series
                    or (editing_name and row.name != change.previous.name)):
                raise HTTPException(409, "其他窗口已修改此图。请记下当前修改并刷新页面后再试。")
            if editing_name:
                row.name = change.metadata.name
            set_labels(db, row, change.metadata.tag if "tag" in fields else row.tag,
                       change.metadata.series if "series" in fields else row.series)
            return describe(row)

    @app.post("/inspect")
    def inspect_image(raw: bytes = Depends(archive_upload)):
        digest = sha256(raw).hexdigest()
        with Session(engine) as db:
            row = db.scalar(select(ArchiveItem).where(matches_image(digest)))
            if row and row.merged_into_id:
                row = db.get(ArchiveItem, row.merged_into_id)
            if row:
                return {"digest": digest, "existing": describe(row)}
        try:
            decoded = decode_archive(raw)
            with decoded.image as image:
                return {"digest": digest, "extension": decoded.extension,
                        "width": image.width, "height": image.height,
                        "media_type": "gif" if decoded.extension == "gif" else "static",
                        "animated": decoded.frame_count > 1, "frame_count": decoded.frame_count,
                        "duration_ms": decoded.duration_ms}
        except (OSError, SyntaxError, ValueError, Image.DecompressionBombError,
                Image.DecompressionBombWarning) as exc:
            if is_gif(raw) and isinstance(exc, ValueError):
                raise HTTPException(422, str(exc)) from exc
            raise HTTPException(422, "无法读取，请使用完整的静态 JPEG 或 PNG") from exc

    @app.get("/")
    def page():
        if not (PAGES / "index.html").is_file():
            return PlainTextResponse("后台的页面还没有打包。先在 frontend/ 文件夹运行 npm run build:admin，再刷新这里。")
        return FileResponse(PAGES / "index.html")

    app.mount("/assets", StaticFiles(directory=PAGES / "assets", check_dir=False))

    return app
