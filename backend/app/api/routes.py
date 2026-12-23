from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Path, Query, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.schemas.archive import Detail, Facets, Failure, LikeResult, MemePage, PageQuery, SearchQuery, Size
from app.services.archive import Archive

router = APIRouter(prefix="/api/v1", responses={
    422: {"model": Failure, "description": "参数错误或游标无效"},
    500: {"model": Failure, "description": "服务异常"},
})
MISSING = {404: {"model": Failure, "description": "档案不存在"}}
COOKIE = "naiwa_visitor"
ItemId = Annotated[int, Path(gt=0, description="收录编号")]


# Open and close in the same sync worker. A queued request must not hold
# a connection or SQLite write lock while waiting for another worker.
@contextmanager
def archive(request: Request) -> Iterator[Archive]:
    state = request.app.state
    with Session(state.engine) as db, db.begin():
        write = request.method in {"PUT", "DELETE"}
        db.connection().exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")
        yield Archive(db, state.root, request.cookies.get(COOKIE))


@router.get("/memes", summary="浏览、搜索、筛选和排行", tags=["档案"])
def list_memes(query: Annotated[SearchQuery, Query()], request: Request) -> MemePage:
    with archive(request) as store:
        return store.search(query)


@router.get("/memes/{id}", summary="单张奶蛙", tags=["档案"], responses=MISSING)
def get_meme(id: ItemId, request: Request) -> Detail:
    with archive(request) as store:
        return store.detail(id)


binary = {"schema": {"type": "string", "format": "binary"}}


@router.get("/memes/{id}/image", summary="图片文件", tags=["档案"], response_class=Response, responses={
    **MISSING,
    200: {"description": "原图或等比预览，超小原图直接返回",
          "content": {"image/png": binary, "image/jpeg": binary},
          "headers": {"Content-Disposition": {"schema": {"type": "string"}}}},
})
def get_image(id: ItemId, request: Request, size: Size = "original", download: bool = False) -> Response:
    with archive(request) as store:
        path, ext = store.image(id, size)
    mime = "image/jpeg" if ext == "jpg" else "image/png"
    disposition = "attachment" if download else "inline"
    return FileResponse(path, media_type=mime, headers={
        "Content-Disposition": f'{disposition}; filename="naiwa-{id}.{ext}"',
    })


@router.get("/memes/{id}/related", summary="相关奶蛙", tags=["档案"], responses=MISSING)
def related(id: ItemId, query: Annotated[PageQuery, Query()], request: Request) -> MemePage:
    with archive(request) as store:
        return store.related(id, query)


@router.get("/tags", summary="标签及馆藏数", tags=["分类"])
def tags(request: Request) -> Facets:
    with archive(request) as store:
        return store.facets(series=False)


@router.get("/series", summary="系列及馆藏数", tags=["分类"])
def series(request: Request) -> Facets:
    with archive(request) as store:
        return store.facets(series=True)


@router.get("/me/likes", summary="当前访客已点赞的奶蛙", tags=["点赞"])
def favorites(query: Annotated[PageQuery, Query()], request: Request) -> MemePage:
    with archive(request) as store:
        return store.favorites(query)


@router.put("/memes/{id}/like", summary="点赞，重复请求不累加", tags=["点赞"],
            responses={**MISSING, 200: {"headers": {"Set-Cookie": {
                "description": "首次点赞时设置匿名访客 Cookie", "schema": {"type": "string"}}}}})
def like(id: ItemId, response: Response, request: Request) -> LikeResult:
    with archive(request) as store:
        result, cookie = store.set_like(id, True)
    if cookie:
        response.set_cookie(COOKIE, cookie, httponly=True, samesite="lax", max_age=31536000, path="/api/v1")
    return result


@router.delete("/memes/{id}/like", summary="取消点赞，重复请求不扣减", tags=["点赞"], responses=MISSING)
def unlike(id: ItemId, request: Request) -> LikeResult:
    with archive(request) as store:
        result, _ = store.set_like(id, False)
    return result
