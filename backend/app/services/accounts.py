"""Private account state. No anonymous visitor token is accepted as a session."""
from collections import OrderedDict, deque
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import compare_digest, token_urlsafe
from threading import BoundedSemaphore, Lock
from time import monotonic
from typing import Literal, overload

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from argon2.low_level import Type
from fastapi import Request, Response
from pydantic import SecretStr
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.database import begin_api_request
from app.models import ArchiveItem, Avatar, MergeLike, User, UserLike, UserSession
from app.schemas.accounts import Me, Profile, WithRecovery
from app.schemas.archive import ErrorCode

COOKIE_PATH = "/api/v1"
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
_hasher = PasswordHasher(type=Type.ID, memory_cost=19456, time_cost=2, parallelism=1)
_dummy = _hasher.hash(token_urlsafe(32))
_hash_slots = BoundedSemaphore(4)


class AccountError(Exception):
    def __init__(self, status: int, code: ErrorCode, message: str):
        self.status, self.code, self.message = status, code, message


class Throttle:
    """Bounded single-process limiter for local development, keyed by peer and operation."""
    def __init__(self):
        self.lock = Lock()
        self.buckets = OrderedDict()

    def check(self, request: Request):
        peer = request.client.host if request.client else "local"
        key = peer, request.method, request.url.path
        with self.lock:
            now = monotonic()
            attempts = self.buckets.setdefault(key, deque())
            self.buckets.move_to_end(key)
            while attempts and attempts[0] <= now - 60:
                attempts.popleft()
            if len(attempts) >= 10:
                raise AccountError(429, "RATE_LIMITED", "请求过于频繁，请稍后重试")
            attempts.append(now)
            if len(self.buckets) > 4096:
                self.buckets.popitem(last=False)


def digest(secret: str) -> str:
    return sha256(secret.encode()).hexdigest()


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
            raise AccountError(401, "INVALID_CREDENTIALS", "用户 ID 或密码错误") from None
    if user is None:
        raise AccountError(401, "INVALID_CREDENTIALS", "用户 ID 或密码错误")


def profile(user: User) -> Me:
    return Me(data=Profile.model_validate(user, from_attributes=True))


def rotate_recovery(user: User) -> WithRecovery:
    code = "NAIWA-" + token_urlsafe(24)
    user.recovery_code_hash = digest(code)
    return WithRecovery(data=profile(user).data, recovery_code=code)


def verify_recovery(user: User | None, code: SecretStr):
    expected = user.recovery_code_hash if user else None
    if not compare_digest(digest(code.get_secret_value()), expected or "0" * 64) or not expected:
        raise AccountError(401, "INVALID_RECOVERY", "用户 ID 或恢复码错误")


def validate_avatar(db: Session, avatar_id: int | None):
    if avatar_id is not None and not db.scalar(select(Avatar.id).where(
            Avatar.id == avatar_id, Avatar.is_active.is_(True)).with_for_update()):
        raise AccountError(422, "INVALID_AVATAR", "请选择可用的官方头像")


def get_user(db: Session, user_id: int, *, lock: bool = True):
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
def transaction(request: Request, *, write=True, throttle=False):
    if throttle:
        request.app.state.throttle.check(request)
    with Session(request.app.state.engine) as db, db.begin():
        begin_api_request(db, write=write)
        yield db


def issue_session(db: Session, user: User, request: Request, response: Response):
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
                        max_age=int(LIFETIME.total_seconds()), path=COOKIE_PATH,
                        secure=request.app.state.secure_cookie or request.url.scheme == "https",
                        httponly=True, samesite="lax")


def forget_cookie(request: Request, response: Response):
    response.delete_cookie(request.app.state.session_cookie, path=COOKIE_PATH,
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
    user.password_hash = "!"
    user.avatar_id = user.recovery_code_hash = user.last_login_at = None
    user.role = "user"
    user.deleted_at = datetime.now(timezone.utc)
