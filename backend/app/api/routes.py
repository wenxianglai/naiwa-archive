from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Path, Query, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.input_limits import PublicRoute, RATE_LIMIT
from app.database import begin_api_request, coordinate_votes
from app.schemas.archive import (
    Categories, Detail, ExploreNeighbors, Facets, Failure, LikeResult, MemePage, MergeFailure, PageQuery, SearchQuery,
    Size, Suggestions, SuggestQuery,
)
from app.schemas.profiles import PicturePeople, ProfilePage, ProfileQuery
from app.services import profiles
from app.services.accounts import AccountError, current, transaction, user_avatar_path
from app.services.archive import Archive, require_media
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
PersonId = Annotated[int, Path(gt=0, le=2**63-1, description="用户编号")]


# Open and close in the same sync worker. A queued request must not hold
# a connection or SQLite write lock while waiting for another worker.
@contextmanager
def archive(request: Request, *, required: bool = False) -> Iterator[Archive]:
    write = request.method in {"PUT", "DELETE"}
    if write:
        check_throttle(request, VOTES, operation="votes")
    state = request.app.state
    with Session(state.engine) as db, db.begin():
        begin_api_request(db, write=write)
        if write:
            coordinate_votes(db)
        user = current(db, request, write=write, required=required)
        yield Archive(db, state.root, user.id if user else None)


@router.get("/memes", summary="浏览、搜索、筛选和排行", tags=["档案"], responses=RATE_LIMIT)
def list_memes(query: Annotated[SearchQuery, Query()], request: Request) -> MemePage:
    if query.q or query.ask:
        check_throttle(request, SEARCH)
    # Preserve the v1 OpenAPI default and distinguish an explicit newest from omission.
    if query.mode != "legacy" and (query.q or query.ask) and "sort" not in request.query_params:
        query.sort = "relevance"
    # Ask before opening the transaction, so that a slow model never holds a connection.
    prompt = model_input(query)
    found = request.app.state.finder(prompt) if prompt else []
    with archive(request) as store:
        return store.search(query, found)


@router.get("/explore-neighbors", summary="探索页相似图片", tags=["档案"], response_model_exclude_none=True)
def explore_neighbors(request: Request) -> ExploreNeighbors:
    state = request.app.state
    if state.explore_index is None:
        return ExploreNeighbors(pairs={}, total=0, matched=0)
    rebuilding = state.explore_rebuild is not None and state.explore_rebuild.ensure(state.root)
    (pairs, total, matched), ready = state.explore_index.snapshot(state.engine, state.root, rebuilding=rebuilding)
    return ExploreNeighbors(pairs=pairs, total=total, matched=matched, ready_ids=ready)


@router.get("/memes/{id}", summary="单张奶蛙", tags=["档案"], responses=READ)
def get_meme(id: ItemId, request: Request) -> Detail:
    with archive(request) as store:
        return store.detail(id)


binary = {"schema": {"type": "string", "format": "binary"}}


@router.get("/users/{id}", summary="公开主页、投稿、已通过的发言和公开点赞", tags=["账号"], responses={
    404: {"model": Failure, "description": "用户不存在、主页或喜欢列表未公开"},
})
def user_page(id: PersonId, query: Annotated[ProfileQuery, Query()], request: Request) -> ProfilePage:
    with archive(request) as store:
        return profiles.profile_page(store, id, query)


@router.get("/users/{id}/avatar", summary="公开主页的自定义头像", tags=["账号"], response_class=Response, responses={
    200: {"content": {"image/png": binary}},
    404: {"model": Failure, "description": "头像不存在或未公开"},
})
def public_avatar(id: PersonId, request: Request):
    with transaction(request, write=False) as db:
        user = profiles.public_user(db, id)
        path = user_avatar_path(request.app.state.root, user)
        if path is None:
            raise AccountError(404, "NOT_FOUND", "找不到头像")
        return Response(path.read_bytes(), media_type="image/png")


@router.get("/memes/{id}/people", summary="公开的投稿人和最近点赞用户", tags=["档案"], responses=READ)
def people(id: ItemId, request: Request) -> PicturePeople:
    with archive(request) as store:
        return profiles.picture_people(store, id)


@router.get("/memes/{id}/image", summary="图片文件", tags=["档案"], response_class=Response, responses={
    **READ, **RATE_LIMIT,
    200: {"description": "原图或等比预览，超小原图直接返回",
          "content": {"image/png": binary, "image/jpeg": binary},
          "headers": {"Content-Disposition": {"schema": {"type": "string"}}}},
})
async def get_image(id: ItemId, request: Request, size: Size = "original", download: bool = False) -> Response:
    state = request.app.state
    if getattr(state, "r2", False) and size != "original" and not download:
        item = require_media(await state.previews.get(state.engine, id))
        return Response(headers={"X-Naiwa-Media": item.r2_key(size), "Content-Disposition": "inline"})
    return await run_in_threadpool(_single_image, id, request, size, download)


def _single_image(id: int, request: Request, size: Size, download: bool) -> Response:
    if size == "original" or download:
        check_throttle(request, ORIGINAL)
    with transaction(request, write=False) as db:
        store = Archive(db, request.app.state.root, user_id=None)
        if getattr(request.app.state, "r2", False):
            item = store.media(id)
            return Response(headers={"X-Naiwa-Media": item.r2_key(size),
                                     "Content-Disposition": "attachment" if download else "inline"})
        path, ext = store.image(id, size)
    mime = "image/jpeg" if ext == "jpg" else "image/png"
    disposition = "attachment" if download else "inline"
    return FileResponse(path, media_type=mime, headers={
        "Content-Disposition": f'{disposition}; filename="naiwa-{id}.{ext}"',
    })


@router.get("/memes/{id}/related", summary="相关奶蛙", tags=["档案"], responses=READ)
def related(id: ItemId, query: Annotated[PageQuery, Query()], request: Request) -> MemePage:
    with archive(request) as store:
        return store.related(id, query)


@contextmanager
def public_metadata(request: Request) -> Iterator[Archive]:
    # 分类和搜索提示不含个人点赞状态，登录后也不必查会话。
    with transaction(request, write=False) as db:
        yield Archive(db, request.app.state.root, user_id=None)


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
def categories(request: Request) -> Categories:
    with public_metadata(request) as store:
        return store.categories()


@router.get("/me/likes", summary="当前用户已点赞的奶蛙", tags=["点赞"], responses=PRIVATE)
def favorites(query: Annotated[PageQuery, Query()], request: Request) -> MemePage:
    with archive(request, required=True) as store:
        return store.favorites(query)


@router.put("/memes/{id}/like", summary="点赞，重复请求不累加", tags=["点赞"], responses=VOTE)
def like(id: ItemId, request: Request) -> LikeResult:
    with archive(request, required=True) as store:
        return store.set_like(id, True)


@router.delete("/memes/{id}/like", summary="取消点赞，重复请求不扣减", tags=["点赞"], responses=VOTE)
def unlike(id: ItemId, request: Request) -> LikeResult:
    with archive(request, required=True) as store:
        return store.set_like(id, False)
