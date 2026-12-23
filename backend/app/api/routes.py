from secrets import token_urlsafe
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app.schemas.archive import Detail, Facets, Failure, LikeResult, MemePage, PageQuery, SearchQuery, Size
from app.services.archive import MockArchive, facets, page
from app.services.images import placeholder

router = APIRouter(prefix="/api/v1", responses={
    422: {"model": Failure, "description": "参数错误或游标无效"},
    500: {"model": Failure, "description": "服务异常"},
})
MISSING = {404: {"model": Failure, "description": "档案不存在"}}
COOKIE = "naiwa_visitor"
ItemId = Annotated[int, Path(gt=0, description="收录编号")]


def archive(request: Request) -> MockArchive:
    return request.app.state.archive


Store = Annotated[MockArchive, Depends(archive)]


def liked_ids(request: Request, store: Store) -> set[int]:
    return store.visitors.get(request.cookies.get(COOKIE), set())


Likes = Annotated[set[int], Depends(liked_ids)]


@router.get("/memes", summary="浏览、搜索、筛选和排行", tags=["档案"])
async def list_memes(query: Annotated[SearchQuery, Query()], store: Store, liked: Likes) -> MemePage:
    return page(store.search(query), query, liked, "memes")


@router.get("/memes/{id}", summary="单张奶蛙", tags=["档案"], responses=MISSING)
async def get_meme(id: ItemId, store: Store, liked: Likes) -> Detail:
    return Detail(data=store.get(id), liked_ids=[id] if id in liked else [])


binary = {"schema": {"type": "string", "format": "binary"}}


@router.get("/memes/{id}/image", summary="图片文件", tags=["档案"], response_class=Response, responses={
    **MISSING,
    200: {"description": "原图或等比预览，超小原图直接返回",
          "content": {"image/png": binary, "image/jpeg": binary},
          "headers": {"Content-Disposition": {"schema": {"type": "string"}}}},
})
def get_image(id: ItemId, store: Store, size: Size = "original", download: bool = False) -> Response:
    store.get(id)
    body, mime, ext = placeholder(id, size)
    disposition = "attachment" if download else "inline"
    return Response(body, media_type=mime, headers={
        "Content-Disposition": f'{disposition}; filename="naiwa-{id}.{ext}"',
    })


@router.get("/memes/{id}/related", summary="相关奶蛙", tags=["档案"], responses=MISSING)
async def related(id: ItemId, query: Annotated[PageQuery, Query()], store: Store, liked: Likes) -> MemePage:
    return page(store.related(id), query, liked, f"related/{id}")


@router.get("/tags", summary="标签及馆藏数", tags=["分类"])
async def tags(store: Store) -> Facets:
    return facets(tag for item in store.items.values() for tag in item.tag)


@router.get("/series", summary="系列及馆藏数", tags=["分类"])
async def series(store: Store) -> Facets:
    return facets(item.series for item in store.items.values() if item.series is not None)


@router.get("/me/likes", summary="当前访客已点赞的奶蛙", tags=["点赞"])
async def favorites(query: Annotated[PageQuery, Query()], store: Store, liked: Likes) -> MemePage:
    rows = [store.get(i) for i in sorted(liked, reverse=True)]
    return page(rows, query, liked, "me/likes")


@router.put("/memes/{id}/like", summary="点赞，重复请求不累加", tags=["点赞"],
            responses={**MISSING, 200: {"headers": {"Set-Cookie": {
                "description": "首次点赞时设置匿名访客 Cookie", "schema": {"type": "string"}}}}})
async def like(id: ItemId, request: Request, response: Response, store: Store) -> LikeResult:
    visitor = request.cookies.get(COOKIE)
    if visitor not in store.visitors:
        visitor = token_urlsafe(24)
        response.set_cookie(COOKIE, visitor, httponly=True, samesite="lax", max_age=31536000, path="/api/v1")
    return store.set_like(id, visitor, True)


@router.delete("/memes/{id}/like", summary="取消点赞，重复请求不扣减", tags=["点赞"], responses=MISSING)
async def unlike(id: ItemId, request: Request, store: Store) -> LikeResult:
    return store.set_like(id, request.cookies.get(COOKIE, ""), False)
