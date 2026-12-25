"""Overview, user, and library-status endpoints for the admin dashboard."""
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from admin.inbox import count_waiting
from admin.manage import as_utc, describe, to_iso
from app.database import begin_request
from app.models import ArchiveItem as Item, User, UserLike
from app.services.accounts import remove_account

DAYS = 14
ACTIVITY_DAYS = 84


def _utc_instant(day: date) -> datetime:
    """The UTC instant of local midnight on `day`. SQLAlchemy writes this to SQLite without
    its zone, which is exactly how the naive-but-UTC column values there are meant to read."""
    return datetime.combine(day, time.min).astimezone(timezone.utc)


def _window() -> list[date]:
    today = date.today()
    return [today - timedelta(days=offset) for offset in range(DAYS - 1, -1, -1)]


def _daily_counts(db: Session, column, days: list[date], *clauses) -> list[int]:
    start, end = _utc_instant(days[0]), _utc_instant(days[-1] + timedelta(days=1))
    values = db.scalars(select(column).where(column >= start, column < end, *clauses)).all()
    counts = Counter(as_utc(value).astimezone().date() for value in values)
    return [counts[day] for day in days]


def _count(db: Session, model, *clauses) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*clauses))


def _sum(db: Session, column, *clauses) -> int:
    return db.scalar(select(func.coalesce(func.sum(column), 0)).where(*clauses))


def read_activity(db: Session) -> list[dict]:
    """What people did in the last twelve weeks, the newest last. The library records only likes so far.
    Like the overview, it leaves out pictures that were taken down."""
    start = _utc_instant(date.today() - timedelta(days=ACTIVITY_DAYS - 1))
    rows = db.execute(
        select(UserLike.user_id, UserLike.meme_id, UserLike.created_at)
        .join(Item, Item.id == UserLike.meme_id)
        .where(UserLike.created_at >= start, Item.deleted_at.is_(None))
        .order_by(UserLike.created_at, UserLike.meme_id)
    )
    return [{"user": user, "picture": picture, "kind": "like", "at": to_iso(at)} for user, picture, at in rows]


def routes(root: Path, engine: Engine, inbox: Path) -> APIRouter:
    router = APIRouter()

    @router.get("/status")
    def status():
        dialect = engine.dialect.name
        library = "" if dialect == "sqlite" else (engine.url.database or "")
        return {"library": library, "temporary": dialect == "sqlite", "storage": str(root),
                "waiting": count_waiting(inbox, engine)}

    @router.get("/overview")
    def overview():
        with Session(engine) as db:
            begin_request(db, write=False)
            days = _window()
            # The days and the totals leave out the same rows, so 今天 +N is always part of the total.
            shown, active = Item.deleted_at.is_(None), User.deleted_at.is_(None)
            likes_by_day = _daily_counts(db, UserLike.created_at, days, UserLike.meme_id == Item.id, shown)
            pictures_by_day = _daily_counts(db, Item.created_at, days, shown)
            users_by_day = _daily_counts(db, User.created_at, days, active)
            series = [{"date": d.isoformat(), "likes": likes, "pictures": pictures, "users": users}
                      for d, likes, pictures, users in zip(days, likes_by_day, pictures_by_day, users_by_day)]

            totals = {
                "pictures": _count(db, Item, shown),
                # The number on the site and in `popular`. Counting UserLike rows would miss
                # the older likes that pg_0003 kept without a row.
                "likes": _sum(db, Item.likes, shown),
                "users": _count(db, User, active),
            }
            month_start = _utc_instant(date.today().replace(day=1))
            users_this_month = _count(db, User, active, User.created_at >= month_start)

            popular = db.scalars(select(Item).where(shown)
                                 .order_by(Item.likes.desc(), Item.id.desc()).limit(5)).all()

            added = db.scalars(select(Item).order_by(Item.created_at.desc()).limit(5)).all()
            removed = db.scalars(select(Item).where(Item.deleted_at.is_not(None))
                                 .order_by(Item.deleted_at.desc()).limit(5)).all()
            merged = ([(r.created_at, r.id, "added") for r in added]
                     + [(r.deleted_at, r.id, "removed") for r in removed])
            merged.sort(key=lambda row: row[0], reverse=True)
            changes = [{"id": item_id, "action": action, "at": to_iso(at)}
                      for at, item_id, action in merged[:5]]

            return {"days": series, "totals": totals, "users_this_month": users_this_month,
                    "popular": [describe(row) for row in popular], "changes": changes}

    @router.get("/users")
    def users():
        with Session(engine) as db:
            begin_request(db, write=False)
            shown_likes = (
                select(UserLike.user_id, func.count().label("likes"))
                .join(Item, Item.id == UserLike.meme_id)
                .where(Item.deleted_at.is_(None))
                .group_by(UserLike.user_id)
                .subquery()
            )
            rows = db.execute(
                select(User, func.coalesce(shown_likes.c.likes, 0))
                .outerjoin(shown_likes, shown_likes.c.user_id == User.id)
                .where(User.deleted_at.is_(None))
                .order_by(User.created_at.desc(), User.id.desc())
            ).all()
            return [{"id": user.id, "username": user.username, "avatar_id": user.avatar_id, "likes": likes,
                     "created_at": to_iso(user.created_at),
                     "last_login_at": to_iso(user.last_login_at) if user.last_login_at else None}
                    for user, likes in rows]

    @router.get("/users/{user_id}/likes")
    def user_likes(user_id: int):
        with Session(engine) as db:
            begin_request(db, write=False)
            user = db.get(User, user_id)
            if user is None or user.deleted_at is not None:
                raise HTTPException(404, "找不到这个用户")
            return db.scalars(
                select(UserLike.meme_id).join(Item, Item.id == UserLike.meme_id)
                .where(UserLike.user_id == user_id, Item.deleted_at.is_(None))
                .order_by(UserLike.created_at.desc(), UserLike.meme_id.desc())
                .limit(3)
            ).all()

    @router.get("/activity")
    def activity():
        with Session(engine) as db:
            begin_request(db, write=False)
            return read_activity(db)

    @router.delete("/users/{user_id}")
    def delete_user(user_id: int):
        with Session(engine) as db, db.begin():
            begin_request(db, write=True)
            user = db.get(User, user_id)
            if user is None or user.deleted_at is not None:
                raise HTTPException(404, "找不到这个用户")
            remove_account(db, user)
            return {"deleted": user_id}

    return router
