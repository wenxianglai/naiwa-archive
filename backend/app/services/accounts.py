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
from sqlalchemy import delete, func, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import begin_api_request
from app.models import (
    ArchiveItem, Avatar, Comment, CommentVote, MergeLike, Notification, Submission, User, UserLike, UserSession,
)
from app.schemas.accounts import AccountLookup, Me, Profile, WithRecovery
from app.schemas.archive import ErrorCode

LIFETIME = timedelta(days=30)
MAX_SESSIONS = 5
# Public examples for whole-password comparison only. Never used as account credentials.
_COMMON_PASSWORDS = frozenset("""
    123456 1234567 12345678 123456789 1234567890 123123 123123123 123321
    654321 7654321 87654321 987654321 0987654321 0123456789 112233 11223344
    121212 1314520 5201314 520520 88888888 66666666 00000000 11111111
    password password1 password123 password1234 passw0rd p@ssw0rd p@ssword
    abcdef abcdefg abcdefgh abc123 abc123456 123abc 123456abc a123456 a12345678
    qwerty qwertyui qwertyuiop qwerty123 qwe123 qweasd qweasdzxc asdfgh asdfghjkl
    1q2w3e 1q2w3e4r 1qaz2wsx zaq12wsx zxcvbn zxcvbnm iloveyou letmein
    admin123 admin123456 administrator welcome welcome1 test123 test123456
    naiwa123 naiwa123456 naiwaarchive naiwa-archive 奶蛙123456 奶蛙档案馆123
""".split()) | {digit * length for digit in "0123456789" for length in range(6, 13)}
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


Feature = Literal["ban", "comment", "submit", "like", "save", "name", "avatar"]
FEATURES = {"comment": "评论", "submit": "投稿", "like": "点赞", "save": "收藏",
            "name": "修改昵称", "avatar": "更换头像"}


def require_feature(user: User, feature: Feature):
    if "ban" in user.restrictions:
        raise AccountError(403, "FORBIDDEN", "账号已封禁")
    if feature in user.restrictions:
        raise AccountError(403, "FORBIDDEN", f"该账号暂时不能{FEATURES[feature]}")


def digest(secret: str) -> str:
    return sha256(secret.encode()).hexdigest()


def login_target(request: Request, account: AccountLookup) -> int | None:
    user_id = account.user_id
    if account.login_name is not None:
        with transaction(request, write=False) as db:
            user_id = db.scalar(select(User.id).where(
                User.login_name == account.login_name, User.deleted_at.is_(None)))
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


def hash_new_password(password: SecretStr) -> str:
    # Never apply the new-password policy to sign-in or to the current password.
    value = password.get_secret_value()
    if value.isspace() or value.casefold() in _COMMON_PASSWORDS:
        raise AccountError(422, "WEAK_PASSWORD", "这个密码太常见，请换一个更难猜的密码")
    return hash_password(password)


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
                begin_api_request(db, write=True)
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


def session_token(request: Request) -> str | None:
    token = request.cookies.get(request.app.state.session_cookie)
    return token if token and len(token) == 43 else None


def auth_required() -> AccountError:
    return AccountError(401, "AUTH_REQUIRED", "请先登录")


@overload
def current(db: Session, request: Request, *, write: bool = False, required: Literal[True] = True) -> User: ...


@overload
def current(db: Session, request: Request, *, write: bool = False, required: bool) -> User | None: ...


def current(db: Session, request: Request, *, write: bool = False, required: bool = True) -> User | None:
    if token := session_token(request):
        stmt = select(UserSession.user_id).where(
            UserSession.token_hash == digest(token), UserSession.expires_at > func.now())
        if not write:
            user = db.scalar(select(User).where(User.id == stmt.scalar_subquery(), User.deleted_at.is_(None)))
            if user is not None and "ban" not in user.restrictions:
                return user
        elif (owner := db.scalar(stmt)) is not None:
            user = get_user(db, owner)
            # 等待用户行锁期间，密码可能已重置，或会话已退出。
            if user is not None and "ban" not in user.restrictions and db.scalar(stmt) == owner:
                return user
    if required:
        raise auth_required()
    return None


@contextmanager
def transaction(request: Request, *, write=True):
    with Session(request.app.state.engine) as db, db.begin():
        begin_api_request(db, write=write)
        yield db


def _cookie_path(request: Request) -> str:
    return request.scope.get("root_path", "").rstrip("/") + "/api/v1"


def issue_session(db: Session, user: User, request: Request, response: Response):
    require_feature(user, "ban")
    now = datetime.now(timezone.utc)
    user.last_login_at = now
    old = request.cookies.get(request.app.state.session_cookie)
    if old:
        db.execute(delete(UserSession).where(UserSession.token_hash == digest(old)))
    db.execute(delete(UserSession).where(UserSession.expires_at <= now))
    # Registration owns the new row, login locks it FOR UPDATE. Each issuer
    # sees the previous commit before making room for one fresh session.
    # Every session has the same lifetime. expires_at preserves subsecond
    # issuance order even on SQLite where created_at has second precision.
    surplus = (select(UserSession.token_hash).where(UserSession.user_id == user.id)
               .order_by(UserSession.expires_at.desc(), UserSession.token_hash.desc())
               .offset(MAX_SESSIONS - 1))
    db.execute(delete(UserSession).where(UserSession.token_hash.in_(surplus))
               .execution_options(synchronize_session=False))
    token = token_urlsafe(32)
    db.add(UserSession(token_hash=digest(token), user_id=user.id, expires_at=now + LIFETIME))
    response.set_cookie(request.app.state.session_cookie, token,
                        max_age=int(LIFETIME.total_seconds()), path=_cookie_path(request),
                        secure=request.app.state.secure_cookie or request.url.scheme == "https",
                        httponly=True, samesite="lax")


def forget_cookie(request: Request, response: Response):
    response.delete_cookie(request.app.state.session_cookie, path=_cookie_path(request),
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
    db.execute(delete(Submission).where(Submission.user_id == user.id))
    db.execute(delete(Notification).where((Notification.user_id == user.id) | (Notification.liker_id == user.id)))
    db.execute(delete(CommentVote).where(CommentVote.user_id == user.id))
    db.execute(delete(Comment).where(Comment.user_id == user.id))
    revoke_all(db, user)
    user.restrictions = []
    user.username = "已注销"
    user.bio = ""
    user.profile_public = user.likes_public = False
    db.execute(update(ArchiveItem).where(ArchiveItem.contributor_id == user.id).values(contributor_id=None))
    user.login_name = None
    user.password_hash = "!"
    user.avatar_id = user.custom_avatar = user.recovery_code_hash = user.last_login_at = None
    user.role = "user"
    user.deleted_at = datetime.now(timezone.utc)
