"""Account endpoints, separate from the loopback-only Admin application."""
from fastapi import APIRouter, Body, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy import delete, select

from app.api.input_limits import PublicRoute, RATE_LIMIT
from app.database import coordinate_votes
from app.models import Avatar, User, UserSession
from app.schemas.accounts import (
    AvatarChoice, Avatars, ChangePassword, EditProfile, Login, Me, PasswordProof,
    Register, ResetPassword, Success, WithRecovery,
)
from app.schemas.archive import Failure
from app.services import accounts as auth
from app.services.rate_limits import CREDENTIALS, PROFILE, REGISTER, check_throttle

router = APIRouter(prefix="/api/v1", route_class=PublicRoute, tags=["账号"], responses={
    401: {"model": Failure, "description": "未登录或凭据无效"},
    403: {"model": Failure, "description": "请求来源或连接不允许"},
    422: {"model": Failure, "description": "参数错误"},
    **RATE_LIMIT,
})
BODY_ERRORS: dict[int | str, dict[str, object]] = {
    400: {"model": Failure, "description": "无法解析请求体"},
    415: {"model": Failure, "description": "需要 application/json"},
    413: {"model": Failure, "description": "请求体超过 32 KiB"},
}


NAME_RESPONSES = {**BODY_ERRORS, 409: {"model": Failure, "description": "用户名已被使用"}}


@router.post("/auth/register", summary="注册并登录，返回一次性显示的恢复码", responses=NAME_RESPONSES)
def register(body: Register, request: Request, response: Response) -> WithRecovery:
    check_throttle(request, REGISTER)
    with auth.transaction(request) as db:
        auth.validate_avatar(db, body.avatar_id)
        user = User(username=body.username, avatar_id=body.avatar_id,
                    password_hash=auth.hash_new_password(body.password))
        db.add(user)
        auth.save_login_name(db, user, body.login_name)
        auth.issue_session(db, user, request, response)
        return auth.rotate_recovery(user)


@router.post("/auth/login", summary="使用用户名或数字账号和密码登录", responses=BODY_ERRORS)
def login(body: Login, request: Request, response: Response) -> Me:
    user_id = auth.login_target(request, body)
    check_throttle(request, CREDENTIALS, target_id=user_id if user_id is not None else f"name:{body.login_name}")
    with auth.transaction(request) as db:
        user = auth.get_user(db, user_id)
        auth.verify_password(user, body.password)
        auth.issue_session(db, user, request, response)
        return auth.profile(user)


@router.post("/auth/logout", summary="退出当前设备", responses=BODY_ERRORS)
def logout(request: Request, response: Response) -> Success:
    with auth.transaction(request) as db:
        if auth.current(db, request, write=True, required=False):
            db.execute(delete(UserSession).where(
                UserSession.token_hash == auth.digest(request.cookies[request.app.state.session_cookie])))
        auth.forget_cookie(request, response)
        return Success()


@router.post("/me/logout-all", summary="退出当前账号的所有设备，包括本机", responses=BODY_ERRORS)
def logout_all(request: Request, response: Response) -> Success:
    with auth.transaction(request) as db:
        user = auth.current(db, request, write=True)
        auth.revoke_all(db, user)
        auth.forget_cookie(request, response)
        return Success()


@router.post("/auth/reset-password", summary="使用恢复码重置密码，换发恢复码并退出所有设备", responses=BODY_ERRORS)
def reset(body: ResetPassword, request: Request, response: Response) -> WithRecovery:
    user_id = auth.login_target(request, body)
    check_throttle(request, CREDENTIALS, target_id=user_id if user_id is not None else f"name:{body.login_name}")
    with auth.transaction(request) as db:
        user = auth.get_user(db, user_id)
        auth.verify_recovery(user, body.recovery_code)
        user.password_hash = auth.hash_new_password(body.new_password)
        if auth.current(db, request, required=False) is user:
            auth.forget_cookie(request, response)
        auth.revoke_all(db, user)
        return auth.rotate_recovery(user)


@router.get("/me", summary="当前账号")
def me(request: Request) -> Me:
    if not auth.session_token(request):
        raise auth.auth_required()
    with auth.transaction(request, write=False) as db:
        return auth.profile(auth.current(db, request))


@router.patch("/me", summary="修改资料和公开范围，或为旧账号设置登录用户名", responses=NAME_RESPONSES)
def edit(body: EditProfile, request: Request) -> Me:
    if body.login_name is not None and body.current_password is not None:
        check_throttle(request, CREDENTIALS, operation="set-login-name")
        with auth.transaction(request) as db:
            user = auth.current(db, request, write=True)
            if user.login_name is not None:
                raise auth.AccountError(422, "INVALID_ARGUMENT", "用户名已设置，不能更改")
            auth.verify_password(user, body.current_password)
            auth.save_login_name(db, user, body.login_name)
            return auth.profile(user)
    check_throttle(request, PROFILE)
    old_avatar = None
    with auth.transaction(request) as db:
        user = auth.current(db, request, write=True)
        if body.username is not None and body.username != user.username:
            auth.require_feature(user, "name")
            user.username = body.username
        if body.bio is not None:
            user.bio = body.bio
        if body.profile_public is not None:
            user.profile_public = body.profile_public
            if not user.profile_public:
                user.likes_public = False
        if body.likes_public is not None:
            if body.likes_public and not user.profile_public:
                raise auth.AccountError(422, "INVALID_ARGUMENT", "请先开启公开主页")
            user.likes_public = body.likes_public
        if "avatar_id" in body.model_fields_set and (body.avatar_id != user.avatar_id or user.custom_avatar):
            auth.require_feature(user, "avatar")
            auth.validate_avatar(db, body.avatar_id)
            old_avatar = auth.retire_avatar(request.app.state.root, user)
            user.avatar_id = body.avatar_id
            user.custom_avatar = None
        result = auth.profile(user)
    auth.finish_avatar(old_avatar)
    return result


@router.put("/me/avatar", summary="上传自定义头像", max_body_size=auth.MAX_AVATAR_BYTES, responses={
    403: {"model": Failure, "description": "来源不允许或未开启自定义头像上传"},
    413: {"model": Failure, "description": "头像图片超过 5 MB"},
    415: {"model": Failure, "description": "请使用 application/octet-stream"},
})
def upload_avatar(request: Request, raw: bytes = Body(media_type="application/octet-stream")) -> Me:
    check_throttle(request, CREDENTIALS)
    with auth.transaction(request, write=False) as db:
        auth.require_feature(auth.current(db, request), "avatar")
    png = auth.encode_user_avatar(raw)
    with auth.transaction(request) as db:
        user = auth.current(db, request, write=True)
        auth.require_feature(user, "avatar")
        new_path, old_path = auth.save_user_avatar(request.app.state.root, user, png)
        result = auth.profile(user)
    auth.finish_avatar(new_path, keep=True, suffix=".upload-pending")
    auth.finish_avatar(old_path)
    return result


@router.get("/me/avatar", summary="当前账号的自定义头像图片", response_class=Response, responses={
    200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}},
    404: {"model": Failure, "description": "找不到头像"},
})
def my_avatar(request: Request):
    with auth.transaction(request) as db:
        user = auth.current(db, request, write=True)
        path = auth.user_avatar_path(request.app.state.root, user)
        if path is None:
            raise auth.AccountError(404, "NOT_FOUND", "找不到头像")
        return Response(path.read_bytes(), media_type="image/png")


@router.put("/me/password", summary="修改密码并退出所有设备", responses=BODY_ERRORS)
def change(body: ChangePassword, request: Request, response: Response) -> Success:
    check_throttle(request, CREDENTIALS)
    with auth.transaction(request) as db:
        user = auth.current(db, request, write=True)
        auth.verify_password(user, body.current_password)
        user.password_hash = auth.hash_new_password(body.new_password)
        auth.revoke_all(db, user)
        auth.forget_cookie(request, response)
        return Success()


@router.post("/me/recovery-code", summary="凭当前密码换发恢复码", responses=BODY_ERRORS)
def recovery(body: PasswordProof, request: Request) -> WithRecovery:
    check_throttle(request, CREDENTIALS)
    with auth.transaction(request) as db:
        user = auth.current(db, request, write=True)
        auth.verify_password(user, body.current_password)
        return auth.rotate_recovery(user)


@router.delete("/me", summary="注销当前账号，撤销所有登录及点赞", responses=BODY_ERRORS)
def remove(body: PasswordProof, request: Request, response: Response) -> Success:
    check_throttle(request, CREDENTIALS)
    old_avatar = None
    with auth.transaction(request) as db:
        coordinate_votes(db)
        user = auth.current(db, request, write=True)
        auth.verify_password(user, body.current_password)
        old_avatar = auth.retire_avatar(request.app.state.root, user)
        auth.remove_account(db, user)
        auth.forget_cookie(request, response)
    auth.finish_avatar(old_avatar)
    return Success()


@router.get("/avatars", summary="可选官方头像")
def avatars(request: Request) -> Avatars:
    with auth.transaction(request, write=False) as db:
        choices = db.scalars(select(Avatar).where(Avatar.is_active.is_(True))
                             .order_by(Avatar.sort_order, Avatar.id))
        return Avatars(
            data=[AvatarChoice(id=row.id, name=row.name) for row in choices],
            allow_custom_avatar=request.app.state.allow_custom_avatar,
        )


@router.get("/avatars/{id}/image", summary="官方头像图片", response_class=Response, responses={
    200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}},
    404: {"model": Failure, "description": "找不到头像"},
})
def image(id: int, request: Request):
    with auth.transaction(request, write=False) as db:
        avatar = db.get(Avatar, id) if 0 < id < 2**31 else None
        if not avatar:
            raise auth.AccountError(404, "NOT_FOUND", "找不到头像")
        if not avatar.is_active:
            owner = auth.current(db, request, required=False)
            if owner is None or owner.avatar_id != id:
                raise auth.AccountError(404, "NOT_FOUND", "找不到头像")
        folder = request.app.state.root / "avatars"
        path = folder / avatar.filename
        if not path.is_file() or not path.resolve().is_relative_to(folder.resolve()):
            raise auth.AccountError(404, "NOT_FOUND", "找不到头像")
        return FileResponse(path, media_type="image/png")
