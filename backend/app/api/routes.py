from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Path, Query, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.input_limits import PublicRoute, RATE_LIMIT
from app.database import begin_api_request, coordinate_votes
from app.services.accounts import current, transaction
from app.schemas.archive import (
    Categories, Detail, ExploreNeighbors, Facets, Failure, LikeResult, MediaRevision, MemePage, MergeFailure, PageQuery, SearchQuery,
    Size, Suggestions, SuggestQuery,
)
from app.services.archive import Archive, require_media
from app.services.media import MIME
from app.services.rate_limits import ORIGINAL, SEARCH, SUGGESTIONS, VOTES, check_throttle
from app.services.search import can_suggest, model_input

router = APIRouter(prefix="/api/v1", route_class=PublicRoute, responses={
    403: {"model": Failure, "description": "请求来源或连接不允许"},
    422: {"model": Failure, "description": "参数错误或游标无效"},
    500: {"model": Failure, "description": "服务异常"},
})
Responses = dict[int | str, dict[str, object]]
MISSING: Responses = {404: {"model": Failure, "description": "档案不存在"}}
READ: Responses = {
    **MISSING,
    307: {"description": "已合并，临时跳转到保留编号", "headers": {"Location": {"schema": {"type": "string"}}}},
}
PRIVATE: Responses = {
    401: {"model": Failure, "description": "请先登录"},
}
VOTE: Responses = {
    **MISSING, **PRIVATE, **RATE_LIMIT,
    415: {"model": Failure, "description": "需要 application/json"},
    413: {"model": Failure, "description": "请求体超过 32 KiB"},
    409: {"description": "已合并，请刷新并重新确认", "model": MergeFailure},
}
ItemId = Annotated[int, Path(gt=0, description="收录编号")]
Revisions = Annotated[Literal["1"] | None, Header(
    alias="X-Naiwa-Media-Revision", description="传 1 时附带当前文件版本，用于图片请求的 revision 参数",
)]


# Open and close in the same sync worker. A queued request must not hold
# a connection or SQLite write lock while waiting for another worker.
@contextmanager
def archive(request: Request, *, required: bool = False, revisions: bool = False) -> Iterator[Archive]:
    write = request.method in {"PUT", "DELETE"}
    if write:
        check_throttle(request, VOTES, operation="votes")
    state = request.app.state
    with Session(state.engine) as db, db.begin():
        begin_api_request(db, write=write)
        if write:
            coordinate_votes(db)
        user = current(db, request, write=write, required=required)
        yield Archive(db, state.root, user.id if user else None, revisions=revisions)


@router.get("/memes", summary="浏览、搜索、筛选和排行", tags=["档案"], responses=RATE_LIMIT)
def list_memes(query: Annotated[SearchQuery, Query()], request: Request, revisions: Revisions = None) -> MemePage:
    if query.q or query.ask:
        check_throttle(request, SEARCH)
    # Preserve the v1 OpenAPI default and distinguish an explicit newest from omission.
    if query.mode != "legacy" and (query.q or query.ask) and "sort" not in request.query_params:
        query.sort = "relevance"
    # Ask before opening the transaction, so that a slow model never holds a connection.
    prompt = model_input(query)
    found = request.app.state.finder(prompt) if prompt else []
    with archive(request, revisions=bool(revisions)) as store:
        return store.search(query, found)


@router.get("/explore-neighbors", summary="探索页相似图片", tags=["档案"], response_model_exclude_none=True)
def explore_neighbors(request: Request) -> ExploreNeighbors:
    state = request.app.state
    if state.explore_index is None:
        return ExploreNeighbors(pairs={}, total=0, matched=0)
    rebuilding = state.explore_rebuild is not None and state.explore_rebuild.ensure(state.root, engine=state.engine)
    (pairs, total, matched), ready = state.explore_index.snapshot(state.engine, state.root, rebuilding=rebuilding)
    return ExploreNeighbors(pairs=pairs, total=total, matched=matched, ready_ids=ready)


@router.get("/memes/{id}", summary="单张奶蛙", tags=["档案"], responses=READ)
def get_meme(id: ItemId, request: Request, revisions: Revisions = None) -> Detail:
    with archive(request, revisions=bool(revisions)) as store:
        return store.detail(id)


binary = {"schema": {"type": "string", "format": "binary"}}


@router.get("/memes/{id}/image", summary="图片文件", tags=["档案"], response_class=Response, responses={
    **READ, **RATE_LIMIT,
    409: {"model": Failure, "description": "指定的媒体版本已变，请重新读取详情"},
    200: {"description": "GIF 预览始终为静态 PNG，静态小图可复用原件",
          "content": {"image/png": binary, "image/jpeg": binary, "image/gif": binary},
          "headers": {"Content-Disposition": {"schema": {"type": "string"}}}},
})
async def get_image(id: ItemId, request: Request, size: Size = "original", download: bool = False,
                    revision: MediaRevision | None = None) -> Response:
    state = request.app.state
    if getattr(state, "r2", False) and size != "original" and not download:
        item = require_media(await state.previews.get(state.engine, id), revision)
        return Response(headers={"X-Naiwa-Media": item.r2_key(size), "Content-Disposition": "inline"})
    return await run_in_threadpool(_single_image, id, request, size, download, revision)


def _single_image(id: int, request: Request, size: Size, download: bool, revision: str | None) -> Response:
    if size == "original" or download:
        check_throttle(request, ORIGINAL)
    with transaction(request, write=False) as db:
        store = Archive(db, request.app.state.root, user_id=None)
        if getattr(request.app.state, "r2", False):
            item = store.media(id, revision)
            return Response(headers={"X-Naiwa-Media": item.r2_key(size),
                                     "Content-Disposition": "attachment" if download else "inline"})
        path, ext = store.image(id, size, revision)
    mime = MIME[ext]
    disposition = "attachment" if download else "inline"
    return FileResponse(path, media_type=mime, headers={
        "Content-Disposition": f'{disposition}; filename="naiwa-{id}.{ext}"',
    })


@router.get("/memes/{id}/related", summary="相关奶蛙", tags=["档案"], responses=READ)
def related(id: ItemId, query: Annotated[PageQuery, Query()], request: Request, revisions: Revisions = None) -> MemePage:
    with archive(request, revisions=bool(revisions)) as store:
        return store.related(id, query)


@contextmanager
def public_metadata(request: Request, *, revisions: bool = False) -> Iterator[Archive]:
    # 分类和搜索提示不含个人点赞状态，登录后也不必查会话。
    with transaction(request, write=False) as db:
        yield Archive(db, request.app.state.root, user_id=None, revisions=revisions)


@router.get("/suggestions", summary="边打字边猜搜索词", tags=["档案"], responses=RATE_LIMIT)
def suggestions(query: Annotated[SuggestQuery, Query()], request: Request) -> Suggestions:
    if not can_suggest(query.q):
        return Suggestions(data=[])
    check_throttle(request, SUGGESTIONS)
    likely = request.app.state.finder.suggest(query.q)
    with public_metadata(request) as store:
        return store.suggestions(query.q, likely)


@router.get("/tags", summary="标签及馆藏数", tags=["分类"])
def tags(request: Request) -> Facets:
    with public_metadata(request) as store:
        return store.facets(series=False)


@router.get("/series", summary="系列及馆藏数", tags=["分类"])
def series(request: Request) -> Facets:
    with public_metadata(request) as store:
        return store.facets(series=True)


@router.get("/categories", summary="标签和系列的馆藏数与封面", tags=["分类"])
def categories(request: Request, revisions: Revisions = None) -> Categories:
    with public_metadata(request, revisions=bool(revisions)) as store:
        return store.categories()


@router.get("/me/likes", summary="当前用户已点赞的奶蛙", tags=["点赞"], responses=PRIVATE)
def favorites(query: Annotated[PageQuery, Query()], request: Request, revisions: Revisions = None) -> MemePage:
    with archive(request, required=True, revisions=bool(revisions)) as store:
        return store.favorites(query)


@router.put("/memes/{id}/like", summary="点赞，重复请求不累加", tags=["点赞"], responses=VOTE)
def like(id: ItemId, request: Request) -> LikeResult:
    with archive(request, required=True) as store:
        return store.set_like(id, True)


@router.delete("/memes/{id}/like", summary="取消点赞，重复请求不扣减", tags=["点赞"], responses=VOTE)
def unlike(id: ItemId, request: Request) -> LikeResult:
    with archive(request, required=True) as store:
        return store.set_like(id, False)
