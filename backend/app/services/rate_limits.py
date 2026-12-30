"""Shared fixed-window quotas. The storage layout and account keys match PR #105."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import ceil

from fastapi import HTTPException, Request
from sqlalchemy import case, delete, func, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.database import begin_api_request
from app.models import AuthThrottle, UserSession
from app.services.accounts import digest

WINDOW = timedelta(seconds=60)


@dataclass(frozen=True)
class Limits:
    peer: int
    account: int | None = None


REGISTER = Limits(10)
CREDENTIALS = Limits(10, 10)
PROFILE = Limits(120, 30)
PUBLISH = Limits(10, 10)
VOTES = Limits(240, 60)
SEARCH = Limits(60)
SUGGESTIONS = Limits(120)
ORIGINAL = Limits(120)


def _consume(db: Session, key: str, limit: int, now: datetime) -> int:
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
    if db.scalar(stmt.returning(AuthThrottle.bucket_hash)) is not None:
        return 0
    # A rejected UPSERT still locks this row until commit. Never renew it on denial.
    until = db.scalars(select(AuthThrottle.expires_at).where(AuthThrottle.bucket_hash == key)).one()
    if until.tzinfo is None:  # SQLite persists naive UTC.
        until = until.replace(tzinfo=timezone.utc)
    return max(1, ceil((until - now).total_seconds()))


def _member_id(db: Session, request: Request) -> int | None:
    # Quota attribution only. The write transaction rechecks the session under the user lock.
    token = request.cookies.get(request.app.state.session_cookie)
    if not token or len(token) != 43:
        return None
    return db.scalar(select(UserSession.user_id).where(
        UserSession.token_hash == digest(token), UserSession.expires_at > func.now()))


def check_throttle(request: Request, limits: Limits, *, target_id: int | str | None = None,
                   operation: str | None = None) -> None:
    """Charge the peer first. Never allocate arbitrary target rows for a blocked peer."""
    peer = request.client.host if request.client else "local"
    group = operation or f"{request.method}:{request.scope['route'].path}"
    # Commit separately, including on invalid credentials. Release the connection
    # before opening a business transaction, hashing passwords or invoking a model.
    with Session(request.app.state.engine) as db, db.begin():
        begin_api_request(db, write=True)
        now = datetime.now(timezone.utc)
        wait = _consume(db, digest(f"{group}:peer:{peer}"), limits.peer, now)
        if not wait and limits.account is not None:
            target = target_id if target_id is not None else _member_id(db, request)
            if target is not None:
                wait = _consume(db, digest(f"{group}:target:{target}"), limits.account, now)
        if not wait:
            expired = (select(AuthThrottle.bucket_hash).where(AuthThrottle.expires_at <= now)
                       .order_by(AuthThrottle.expires_at).limit(100).with_for_update(skip_locked=True))
            db.execute(delete(AuthThrottle).where(AuthThrottle.bucket_hash.in_(expired))
                       .execution_options(synchronize_session=False))
    if wait:
        raise HTTPException(429, headers={"Retry-After": str(wait)})
