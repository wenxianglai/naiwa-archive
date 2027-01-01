"""Opt-in gallery reads. Run explicitly with python -m pytest benchmarks/cloud_queries.py."""
from collections import Counter
from contextlib import contextmanager
from datetime import timedelta
from hashlib import sha256
import json
from math import ceil
from time import monotonic, perf_counter_ns

import pytest
from sqlalchemy import delete, event, insert, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import begin_api_request
from app.models import ArchiveItem, MemeTag, User, UserLike
from app.schemas.archive import PageQuery, SearchQuery
from app.services.archive import Archive
from tests.cloud_support.gallery import EPOCH, gallery as gallery, local_postgres as local_postgres, project as project

SEED, BASE, ROUNDS = 17, 24, 20
SIZES = (BASE, 2400)


def _repeat_metadata(conn, size):
    """Copy whole blocks, preserving the tag and vote references at each offset."""
    for model in (ArchiveItem, MemeTag, UserLike):
        table = model.__table__
        original = conn.execute(select(table).order_by(*table.primary_key)).mappings().all()
        copies = []
        for offset in range(BASE, size, BASE):
            for row in original:
                copy = dict(row)
                if model is ArchiveItem:
                    # Let the identity sequence allocate consecutive IDs in the fresh store.
                    key = copy.pop("id") + offset
                    copy["sha256"] = sha256(f"bench:{key}".encode()).hexdigest()
                else:
                    copy["meme_id"] += offset
                copies.append(copy)
        if copies:
            conn.execute(insert(model), copies)


@contextmanager
def dataset(gallery, size):
    """All writes go to a fresh metadata fixture, before measurement starts."""
    if type(size) is not int or size not in SIZES:
        raise ValueError("Unexpected gallery size")
    with gallery(seed=SEED, size=BASE) as (root, engine):
        with engine.begin() as conn:
            # Of 16 visible pictures, 6 keep both tags, 6 only 晚安 and 4 only 月亮.
            conn.execute(delete(MemeTag).where(
                MemeTag.position == 1, (MemeTag.meme_id % 12).in_((1, 2, 3, 7, 8)),
            ))
            # A legacy vote counts towards popularity but belongs to neither viewer.
            # It shares a relevance tier with two-vote pictures and ranks below them by likes.
            conn.execute(update(ArchiveItem).where(ArchiveItem.id == 22).values(
                likes=1, legacy_likes=1, updated_at=EPOCH + timedelta(minutes=23),
            ))
            if size > BASE:
                _repeat_metadata(conn, size)

            # Make the newest favorite differ from the highest ID. Copies tie on vote times.
            user_id = conn.execute(select(User.id).order_by(User.id).limit(1)).scalar_one()
            latest = EPOCH + timedelta(days=1)
            conn.execute(update(UserLike).where(UserLike.user_id == user_id, UserLike.meme_id == 2)
                         .values(created_at=latest))
            conn.execute(update(ArchiveItem).where(ArchiveItem.id == 2).values(updated_at=latest))
            if engine.name == "postgresql":
                conn.exec_driver_sql("ANALYZE memes, meme_tags, tags, series, user_likes")
        yield root, engine, user_id


def cases(engine, user_id, limit):
    """Compute expected pages independently of Archive's SQL, before any measurements."""
    with Session(engine) as db:
        begin_api_request(db, write=False)
        likes = select(UserLike.meme_id, UserLike.created_at).where(UserLike.user_id == user_id)
        votes = {item: created for item, created in db.execute(likes)}
        rows = db.scalars(select(ArchiveItem).order_by(ArchiveItem.id.desc()))
        visible = [r.as_meme() for r in rows if r.deleted_at is None and r.merged_into_id is None]
    # All text hits are exact tag matches. In this fixture positive counts share one popularity tier.
    text = sorted((r for r in visible if "晚安" in r.tag), key=lambda r: r.likes > 0, reverse=True)
    both = [r for r in visible if {"晚安", "月亮"} <= set(r.tag)]
    favorites = sorted((r for r in visible if r.id in votes), key=lambda r: (votes[r.id], r.id), reverse=True)
    ranking = sorted(visible, key=lambda r: (r.likes, r.id), reverse=True)
    return votes, (
        ("list", SearchQuery.model_validate({"limit": limit}), visible),
        ("text", SearchQuery.model_validate({"q": "晚安", "mode": "text", "sort": "relevance", "limit": limit}), text),
        ("tags", SearchQuery.model_validate({"tag": ["晚安", "月亮"], "limit": limit}), both),
        ("favorites", PageQuery.model_validate({"limit": limit}), favorites),
        ("ranking", SearchQuery.model_validate({"sort": "likes", "limit": limit}), ranking),
    )


def plan_nodes(plan) -> Counter[str]:
    # Never retain expressions, aliases, relation names or bind values.
    counts = Counter([plan["Node Type"]])
    for child in plan.get("Plans", ()):
        counts.update(plan_nodes(child))
    return counts


def plan_summary(plan):
    return {"root": plan["Node Type"], "estimated_rows": plan["Plan Rows"],
            "total_cost": plan["Total Cost"], "nodes": plan_nodes(plan)}


def read(root, engine, user_id, query, *, explain=False, samples=None):
    count = 0
    statements = []
    violation = None

    def reject(reason):
        nonlocal violation
        violation = reason
        raise AssertionError(reason)

    def reject_checkout(*_):
        reject("Additional connection in a gallery read")

    def record(conn, cursor, statement, parameters, context, many):
        nonlocal count
        if statement.split(None, 1)[0].upper() not in {"SELECT", "WITH"}:
            reject("Unexpected operation in a gallery read")
        count += 1
        if explain and engine.name == "postgresql":
            statements.append((statement, parameters))

    with Session(engine) as db:
        begin_api_request(db, write=False)
        conn = db.connection()
        if engine.name == "sqlite":
            conn.exec_driver_sql("PRAGMA query_only=ON")
        else:
            conn.exec_driver_sql("SET LOCAL work_mem='4MB'; SET LOCAL temp_file_limit='16MB'")
        archive = Archive(db, root, user_id)
        # Only this connection has the SQL counter and read-only settings.
        pool = engine.pool
        event.listen(conn, "before_cursor_execute", record)
        event.listen(pool, "checkout", reject_checkout)
        try:
            if samples is not None:
                start = perf_counter_ns()
            page = archive.search(query) if isinstance(query, SearchQuery) else archive.favorites(query)
            if violation is not None:
                raise AssertionError(violation)
            if samples is not None:
                samples.append(perf_counter_ns() - start)
        finally:
            event.remove(pool, "checkout", reject_checkout)
            event.remove(conn, "before_cursor_execute", record)
            if engine.name == "sqlite":
                conn.exec_driver_sql("PRAGMA query_only=OFF")
        plans = []
        for sql, params in statements:
            result = conn.exec_driver_sql("EXPLAIN (FORMAT JSON) " + sql, params).scalar_one()
            plans.append(plan_summary(result[0]["Plan"]))
    return page, count, plans


def checked_pages(root, engine, user_id, size):
    limit = 4 if size == BASE else 20
    votes, workloads = cases(engine, user_id, limit)
    assert [len(rows) for _, _, rows in workloads] == [n * (size // BASE) for n in (16, 12, 6, 8, 16)]
    for name, query, expected in workloads:
        for suffix, offset in (("first", 0), ("cursor", limit)):
            page, count, plans = read(root, engine, user_id, query, explain=True)
            batch = expected[offset:offset + limit]
            if (not batch or page.total != len(expected) or page.data != batch
                    or page.liked_ids != [row.id for row in batch if row.id in votes]
                    or bool(page.next_cursor) != (offset + limit < len(expected))):
                raise AssertionError(f"{name}_{suffix} disagrees with the fixture")
            assert count == (2 if offset else 1), f"{name}_{suffix}"
            yield f"{name}_{suffix}", query, page, count, plans
            query = query.model_copy(update={"cursor": page.next_cursor})


def percentiles(samples):
    ordered = sorted(samples)
    return {f"p{p}_ms": round(ordered[ceil(len(ordered) * p / 100) - 1] / 1e6, 3) for p in (50, 95)}


def measure(root, engine, user_id, size):
    deadline = monotonic() + 90
    results = {}
    for name, query, reference, count, plans in checked_pages(root, engine, user_id, size):
        samples: list[int] = []
        for _ in range(ROUNDS):
            if monotonic() > deadline:
                pytest.fail("Gallery benchmark exceeded 90 seconds")
            page, actual, _ = read(root, engine, user_id, query, samples=samples)
            if page != reference or actual != count:
                raise AssertionError(f"{name} changed results or SQL count")
        results[name] = dict(sql=count, total=reference.total, limit=query.limit, plans=plans, **percentiles(samples))
    return dict(database=engine.name, version=engine.dialect.server_version_info, size=size,
                seed=SEED, rounds=ROUNDS, results=results)


@pytest.mark.parametrize("size", SIZES)
def test_gallery_benchmark(gallery, size, capfd):
    try:
        with dataset(gallery, size) as (root, engine, user_id):
            report = measure(root, engine, user_id, size)
    except SQLAlchemyError as exc:
        # Driver exceptions can include the complete statement and its bound values.
        pytest.fail(f"Gallery benchmark failed: {type(exc).__name__}", pytrace=False)
    with capfd.disabled():
        print("\n" + json.dumps(report, sort_keys=True))
