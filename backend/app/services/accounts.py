"""Private account state. No anonymous visitor token is accepted as a session."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import logging
import os
from pathlib import Path
import re
from secrets import compare_digest, token_urlsafe
from threading import BoundedSemaphore
from typing import Literal, overload
from uuid import uuid4
import warnings

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from argon2.low_level import Type
from fastapi import Request, Response
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import SecretStr
from sqlalchemy import case, delete, func, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import begin_request
from app.models import ArchiveItem, AuthThrottle, Avatar, MergeLike, User, UserLike, UserSession
from app.schemas.accounts import AccountLookup, Me, Profile, WithRecovery
from app.schemas.archive import ErrorCode

LIFETIME = timedelta(days=30)
THROTTLE_WINDOW = timedelta(seconds=60)
THROTTLE_LIMIT = 10
MAX_AVATAR_BYTES = 5 * 1024 * 1024
USER_AVATAR_FORMATS = ("JPEG", "PNG", "WEBP")
_HEX_VERSION = re.compile(r"^[0-9a-f]{32}$")
_hasher = PasswordHasher(type=Type.ID, memory_cost=19456, time_cost=2, parallelism=1)
_dummy = _hasher.hash(token_urlsafe(32))
_hash_slots = BoundedSemaphore(4)
logger = logging.getLogger(__name__)


class AccountError(Exception):
    def __init__(self, status: int, code: ErrorCode, message: str):
        self.status, self.code, self.message = status, code, message


def digest(secret: str) -> str:
    return sha256(secret.encode()).hexdigest()


def check_throttle(request: Request, *, target_id: int | str | None = None) -> None:
    peer = request.client.host if request.client else "local"
    operation = f"{request.method}:{request.scope['route'].path}"
    keys = [digest(f"{operation}:peer:{peer}")]
    if target_id is not None:
        keys.append(digest(f"{operation}:target:{target_id}"))

    with Session(request.app.state.engine) as db, db.begin():
        begin_request(db, write=True)
        now = datetime.now(timezone.utc)
        expired = AuthThrottle.expires_at <= now
        insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else postgresql_insert
        allowed = True
        for key in keys:
            stmt = insert(AuthThrottle).values(bucket_hash=key, attempts=1, expires_at=now + THROTTLE_WINDOW)
            stmt = stmt.on_conflict_do_update(
                index_elements=[AuthThrottle.bucket_hash],
                set_={
                    "attempts": case((expired, 1), else_=AuthThrottle.attempts + 1),
                    "expires_at": case((expired, stmt.excluded.expires_at), else_=AuthThrottle.expires_at),
                },
                where=expired | (AuthThrottle.attempts < THROTTLE_LIMIT),
            )
            if db.scalar(stmt.returning(AuthThrottle.bucket_hash)) is None:
                allowed = False
                break
        # 清理时跳过其他事务锁定的记录，避免与计数更新互相等待。
        expired_keys = select(AuthThrottle.bucket_hash).where(expired).limit(100).with_for_update(skip_locked=True)
        db.execute(delete(AuthThrottle).where(AuthThrottle.bucket_hash.in_(expired_keys))
                   .execution_options(synchronize_session=False))
    if not allowed:
        raise AccountError(429, "RATE_LIMITED", "请求过于频繁，请稍后重试")


def login_target(request: Request, account: AccountLookup) -> int | None:
    user_id = account.user_id
    if account.login_name is not None:
        with transaction(request, write=False) as db:
            user_id = db.scalar(select(User.id).where(
                User.login_name == account.login_name, User.deleted_at.is_(None)))
    # 同一账号用用户名、数字账号登录时共享额度；未知用户名也有限制。
    check_throttle(request, target_id=user_id if user_id is not None else f"name:{account.login_name}")
    return user_id


def save_login_name(db: Session, user: User, name: str | None) -> None:
    user.login_name = name
    try:
        db.flush()
    except IntegrityError as exc:
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint != "uq_users_login_name" and str(exc.orig) != "UNIQUE constraint failed: users.login_name":
            raise
        raise AccountError(409, "LOGIN_NAME_TAKEN", "这个用户名已被使用，请换一个") from None


def hash_password(password: SecretStr) -> str:
    with _hash_slots:
        return _hasher.hash(password.get_secret_value())


def verify_password(user: User | None, password: SecretStr):
    with _hash_slots:
        try:
            _hasher.verify(user.password_hash if user else _dummy, password.get_secret_value())
        except (VerificationError, InvalidHashError):
            raise AccountError(401, "INVALID_CREDENTIALS", "账号或密码错误") from None
    if user is None:
        raise AccountError(401, "INVALID_CREDENTIALS", "账号或密码错误")


def profile(user: User) -> Me:
    return Me(data=Profile.model_validate(user, from_attributes=True))


def rotate_recovery(user: User) -> WithRecovery:
    code = "NAIWA-" + token_urlsafe(24)
    user.recovery_code_hash = digest(code)
    return WithRecovery(data=profile(user).data, recovery_code=code)


def verify_recovery(user: User | None, code: SecretStr):
    expected = user.recovery_code_hash if user else None
    if not compare_digest(digest(code.get_secret_value()), expected or "0" * 64) or not expected:
        raise AccountError(401, "INVALID_RECOVERY", "账号或恢复码错误")


def validate_avatar(db: Session, avatar_id: int | None):
    if avatar_id is not None and not db.scalar(select(Avatar.id).where(
            Avatar.id == avatar_id, Avatar.is_active.is_(True)).with_for_update()):
        raise AccountError(422, "INVALID_AVATAR", "请选择可用的官方头像")


def encode_user_avatar(raw: bytes) -> bytes:
    if not raw:
        raise AccountError(422, "INVALID_ARGUMENT", "请选择头像图片")
    if len(raw) > MAX_AVATAR_BYTES:
        raise AccountError(413, "INVALID_ARGUMENT", "头像图片不能超过 5 MB")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw), formats=USER_AVATAR_FORMATS) as source:
                if getattr(source, "is_animated", False):
                    raise AccountError(422, "INVALID_ARGUMENT", "头像暂不支持动图")
                source.verify()
            with Image.open(BytesIO(raw), formats=USER_AVATAR_FORMATS) as source:
                image = ImageOps.exif_transpose(source)
                image.load()
                with image, image.convert("RGBA") as rgba, ImageOps.fit(rgba, (256, 256)) as square:
                    square.info.clear()
                    output = BytesIO()
                    square.save(output, format="PNG")
                    return output.getvalue()
    except AccountError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombWarning, ValueError, OSError):
        raise AccountError(422, "INVALID_ARGUMENT", "请上传有效的 PNG、JPEG 或 WebP 图片") from None


def user_avatar_path(root: Path, user: User) -> Path | None:
    version = user.custom_avatar
    if not version or not _HEX_VERSION.match(version):
        return None
    folder = (root / "user_avatars").resolve()
    path = folder / f"{user.id}-{version}.png"
    if folder != root.resolve() / "user_avatars" or path.is_symlink() or not path.is_file():
        return None
    return path


def retire_avatar(root: Path, user: User) -> Path | None:
    path = user_avatar_path(root, user)
    if path is not None:
        path.with_suffix(".pending").touch()
    return path


def finish_avatar(path: Path | None, *, keep: bool = False, suffix: str = ".pending") -> None:
    if path is None:
        return
    try:
        if not keep:
            path.unlink(missing_ok=True)
        path.with_suffix(suffix).unlink(missing_ok=True)
    except OSError:
        logger.warning("头像文件暂时无法清理，稍后重试")


def retry_avatar_cleanup(root: Path, engine: Engine) -> None:
    # 标记可能来自已经回滚的事务。和上传共用账号锁，以数据库提交后的版本为准。
    try:
        folder = (root / "user_avatars").resolve()
        if folder != root.resolve() / "user_avatars":
            return
        for marker in folder.glob("*pending"):
            match = re.fullmatch(r"([1-9][0-9]{0,18})-([0-9a-f]{32})\.(?:upload-)?pending", marker.name)
            if not match or int(match[1]) >= 2**63:
                continue
            with Session(engine) as db, db.begin():
                begin_request(db, write=True)
                user = db.get(User, int(match[1]), with_for_update=True)
                if user is not None and marker.is_file():
                    finish_avatar(marker.with_suffix(".png"), keep=user.custom_avatar == match[2],
                                  suffix=marker.suffix)
    except (OSError, SQLAlchemyError):
        logger.warning("头像清理任务暂时不可用，稍后重试")


def save_user_avatar(root: Path, user: User, png: bytes) -> tuple[Path, Path | None]:
    old_path = retire_avatar(root, user)
    version = uuid4().hex
    folder = (root / "user_avatars").resolve()
    if folder != root.resolve() / "user_avatars":
        raise OSError("头像目录无效")
    folder.mkdir(parents=True, exist_ok=True)
    new_path = folder / f"{user.id}-{version}.png"
    output = new_path.open("xb")
    try:
        with output:
            new_path.with_suffix(".upload-pending").touch()
            output.write(png)
            output.flush()
            os.fsync(output.fileno())
    except BaseException:
        finish_avatar(new_path, suffix=".upload-pending")
        raise
    user.custom_avatar = version
    user.avatar_id = None
    return new_path, old_path


def get_user(db: Session, user_id: int | None, *, lock: bool = True):
    stmt = select(User).where(User.id == user_id, User.deleted_at.is_(None))
    return db.scalar(stmt.with_for_update() if lock else stmt)


@overload
def current(db: Session, request: Request, *, write: bool = False, required: Literal[True] = True) -> User: ...


@overload
def current(db: Session, request: Request, *, write: bool = False, required: bool) -> User | None: ...


def current(db: Session, request: Request, *, write: bool = False, required: bool = True) -> User | None:
    token = request.cookies.get(request.app.state.session_cookie)
    if token and len(token) == 43:
        stmt = select(UserSession.user_id).where(
            UserSession.token_hash == digest(token), UserSession.expires_at > func.now())
        owner = db.scalar(stmt)
        if owner is not None:
            user = get_user(db, owner, lock=write)
            # A password reset or logout may have committed while we waited.
            if user is not None and (not write or db.scalar(stmt) == owner):
                return user
    if required:
        raise AccountError(401, "AUTH_REQUIRED", "请先登录")
    return None


@contextmanager
def transaction(request: Request, *, write=True):
    with Session(request.app.state.engine) as db, db.begin():
        begin_request(db, write=write)
        yield db


def cookie_path(request: Request) -> str:
    return request.scope.get("root_path", "").rstrip("/") + "/api/v1"


def issue_session(db: Session, user: User, request: Request, response: Response):
    now = datetime.now(timezone.utc)
    user.last_login_at = now
    old = request.cookies.get(request.app.state.session_cookie)
    if old:
        db.execute(delete(UserSession).where(UserSession.token_hash == digest(old)))
    db.execute(delete(UserSession).where(UserSession.expires_at <= now))
    token = token_urlsafe(32)
    db.add(UserSession(token_hash=digest(token), user_id=user.id, expires_at=now + LIFETIME))
    response.set_cookie(request.app.state.session_cookie, token,
                        max_age=int(LIFETIME.total_seconds()), path=cookie_path(request),
                        secure=request.app.state.secure_cookie or request.url.scheme == "https",
                        httponly=True, samesite="lax")


def forget_cookie(request: Request, response: Response):
    response.delete_cookie(request.app.state.session_cookie, path=cookie_path(request),
                           secure=request.app.state.secure_cookie or request.url.scheme == "https",
                           httponly=True, samesite="lax")


def revoke_all(db: Session, user: User):
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))


def remove_account(db: Session, user: User):
    # Match the ascending row order used by bulk admin edits. Include trash
    # so restoring an image never revives a deleted account's vote.
    ids = select(UserLike.meme_id).where(UserLike.user_id == user.id)
    for item in db.scalars(select(ArchiveItem).where(ArchiveItem.id.in_(ids))
                           .order_by(ArchiveItem.id).with_for_update()):
        item.likes -= 1
    db.execute(delete(MergeLike).where(MergeLike.user_id == user.id))
    db.execute(delete(UserLike).where(UserLike.user_id == user.id))
    revoke_all(db, user)
    user.username = "已注销"
    user.login_name = None
    user.password_hash = "!"
    user.avatar_id = user.custom_avatar = user.recovery_code_hash = user.last_login_at = None
    user.role = "user"
    user.deleted_at = datetime.now(timezone.utc)
