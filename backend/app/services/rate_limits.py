"""Shared fixed-window quotas for public API operations."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import ceil
from typing import cast

from fastapi import HTTPException, Request
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry
from sqlalchemy import Delete, SQLColumnExpression, case, delete, func, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.database import begin_api_request
from app.models import AuthThrottle, UserSession
from app.services.accounts import digest, session_token, transaction

WINDOW = timedelta(seconds=60)
REDIS_KEY_PREFIX = "naiwa:throttle:v1"

_CONSUME_BUCKET = """
local attempts = redis.call('GET', KEYS[1])
if not attempts then
    redis.call('SET', KEYS[1], 1, 'PX', ARGV[2])
    return 0
end
if tonumber(attempts) < tonumber(ARGV[1]) then
    redis.call('INCR', KEYS[1])
    return 0
end
local remaining = redis.call('PTTL', KEYS[1])
if remaining < 0 then
    return redis.error_reply('Quota bucket has no expiry')
end
return math.max(1, math.ceil(remaining / 1000))
"""


class RedisThrottle:
    def __init__(self, url: str, prefix: str):
        if not prefix:
            raise ValueError("NAIWA_REDIS_KEY_PREFIX 不能为空")
        try:
            self._client = Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1,
                                          retry=Retry(NoBackoff(), 0))
        except ValueError:
            raise ValueError("NAIWA_REDIS_URL 无效") from None
        self._prefix = prefix

    def consume(self, key: str, limit: int) -> int:
        """Return zero if admitted, otherwise the remaining seconds rounded up."""
        # A lost reply may follow a successful charge. Never retry a mutation.
        return cast(int, self._client.eval(_CONSUME_BUCKET, 1, f"{self._prefix}:{key}",
                                           limit, int(WINDOW.total_seconds() * 1000)))

    def ping(self) -> None:
        self._client.ping()

    def close(self) -> None:
        self._client.close()


@dataclass(frozen=True)
class Limits:
    peer: int
    account: int | None = None


REGISTER = Limits(10)
CREDENTIALS = Limits(10, 10)
PROFILE = Limits(120, 30)
VOTES = Limits(240, 60)
SEARCH = Limits(60)
SUGGESTIONS = Limits(120)
ORIGINAL = Limits(120)


def _cleanup(now: datetime, allowed: SQLColumnExpression[bool] | None = None) -> Delete:
    expired = select(AuthThrottle.bucket_hash).where(AuthThrottle.expires_at <= now)
    if allowed is not None:
        expired = expired.where(allowed)
    expired = expired.order_by(AuthThrottle.expires_at).limit(100).with_for_update(skip_locked=True)
    return delete(AuthThrottle).where(AuthThrottle.bucket_hash.in_(expired)).execution_options(synchronize_session=False)


def _consume(db: Session, key: str, limit: int, now: datetime, *, cleanup: bool = False) -> int:
    """Return zero when admitted, otherwise the seconds until the existing window ends."""
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else postgresql_insert
    expired = AuthThrottle.expires_at <= now
    stmt = insert(AuthThrottle).values(bucket_hash=key, attempts=1, expires_at=now + WINDOW)
    stmt = stmt.on_conflict_do_update(
        index_elements=[AuthThrottle.bucket_hash],
        set_={
            "attempts": case((expired, 1), else_=AuthThrottle.attempts + 1),
            "expires_at": case((expired, stmt.excluded.expires_at), else_=AuthThrottle.expires_at),
        },
        where=expired | (AuthThrottle.attempts < limit),
    )
    charge = stmt.returning(AuthThrottle.bucket_hash)
    if cleanup:
        # 同一条语句看见的是续期前的窗口，清理时要跳过本次计数的行。拒绝请求时不清理。
        admitted = charge.cte("admitted")
        prune = _cleanup(now, select(admitted).exists() & (AuthThrottle.bucket_hash != key)).cte()
        charged = db.scalar(select(admitted.c.bucket_hash).add_cte(prune))
    else:
        charged = db.scalar(charge)
    if charged is not None:
        return 0
    # A rejected UPSERT still locks this row until commit. Never renew it on denial.
    until = db.scalars(select(AuthThrottle.expires_at).where(AuthThrottle.bucket_hash == key)).one()
    if until.tzinfo is None:  # SQLite persists naive UTC.
        until = until.replace(tzinfo=timezone.utc)
    return max(1, ceil((until - now).total_seconds()))


def _member_id(db: Session, token: str) -> int | None:
    # Quota attribution only. The write transaction rechecks the session under the user lock.
    return db.scalar(select(UserSession.user_id).where(
        UserSession.token_hash == digest(token), UserSession.expires_at > func.now()))


def _redis_wait(request: Request, throttle: RedisThrottle, limits: Limits, group: str,
                peer_key: str, target_id: int | str | None) -> int:
    wait = throttle.consume(peer_key, limits.peer)
    if wait or limits.account is None:
        return wait
    if target_id is None and (token := session_token(request)):
        with transaction(request, write=False) as db:
            target_id = _member_id(db, token)
    return throttle.consume(digest(f"{group}:target:{target_id}"), limits.account) if target_id is not None else 0


def _sql_wait(request: Request, limits: Limits, group: str, peer_key: str, target_id: int | str | None) -> int:
    # Commit separately, including on invalid credentials. Release the connection
    # before opening a business transaction, hashing passwords or invoking a model.
    with Session(request.app.state.engine) as db, db.begin():
        begin_api_request(db, write=True)
        now = datetime.now(timezone.utc)
        cleanup = limits.account is None and db.get_bind().dialect.name == "postgresql"
        wait = _consume(db, peer_key, limits.peer, now, cleanup=cleanup)
        if not wait and limits.account is not None:
            if target_id is None and (token := session_token(request)):
                target_id = _member_id(db, token)
            if target_id is not None:
                wait = _consume(db, digest(f"{group}:target:{target_id}"), limits.account, now)
        if not wait and not cleanup:
            db.execute(_cleanup(now))
    return wait


def check_throttle(request: Request, limits: Limits, *, target_id: int | str | None = None,
                   operation: str | None = None) -> None:
    """Charge the peer first. Never allocate arbitrary target buckets for a blocked peer."""
    peer = request.client.host if request.client else "local"
    group = operation or f"{request.method}:{request.scope['route'].path}"
    peer_key = digest(f"{group}:peer:{peer}")
    throttle: RedisThrottle | None = request.app.state.redis_throttle
    if throttle is None:
        wait = _sql_wait(request, limits, group, peer_key, target_id)
    else:
        try:
            wait = _redis_wait(request, throttle, limits, group, peer_key, target_id)
        except RedisError:
            raise HTTPException(503) from None
    if wait:
        raise HTTPException(429, headers={"Retry-After": str(wait)})
