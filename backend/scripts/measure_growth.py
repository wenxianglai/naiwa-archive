"""Times the algorithms in archive.py while the library grows. 服务器 in the admin draws the result.

Run from backend/ with python -m scripts.measure_growth, after a change of these algorithms. It needs the PostgreSQL
that docs/POSTGRES.md sets up. It works in a schema of its own and drops it, so it never reads or changes the library.
"""
import hashlib
import json
import os
import statistics
import time
from datetime import date
from itertools import cycle
from pathlib import Path
from random import Random

os.environ["NAIWA_TEST_POSTGRES"] = "1"  # store() then uses a throwaway schema, never the real one

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from app.database import begin_request
from app.models import ArchiveItem, MemeTag, Series, SimilarMeme, Tag
from app.schemas.archive import PageQuery, SearchQuery
from app.services.archive import Archive, cursor_key, token
from scripts.find_similar import STORED
from tests.stores import store

ROOT = Path(__file__).resolve().parents[2]
SEED = json.loads((ROOT / "frontend/demo/library.json").read_text(encoding="utf-8"))["pictures"]
SERIES = sorted({p["series"] for p in SEED if p["series"]})
TAGS = sorted({name for p in SEED for name in p["tag"]})
WORD = "奶蛙"  # In every name, so it finds all pictures. Their number decides how long a search takes.
OUT = ROOT / "frontend/src/admin/features/server/growth.json"
SIZES = [120, 500, 1000, 2000, 5000, 10000, 20000]
ROUNDS, CALLS, WARMUP = 5, 20, 5
RNG = Random(2026)


def seed(db, lo, hi, series_ids, tag_ids):
    """Insert memes [lo, hi). They repeat the 40 pictures of the demo, so every label keeps its share.

    Each picture has a name, because a search also reads the names, and that takes time."""
    rows = []
    links: list[dict[str, int]] = []
    similar: list[dict[str, int]] = []
    for i in range(lo, hi):
        sample = SEED[i % len(SEED)]
        rows.append({
            "id": i + 1, "name": f"第 {i + 1} 张奶蛙", "series_id": series_ids[sample["series"]],
            "likes": max(0, sample["likes"] + RNG.randint(-30, 30)),
            "sha256": hashlib.sha256(f"growth-{i}".encode()).hexdigest(),
            "extension": "jpg", "width": 640, "height": 640, "file_size": 65536,
        })
        links.extend({"meme_id": i + 1, "tag_id": tag_ids[name], "position": pos}
                     for pos, name in enumerate(sample["tag"]))
        offsets = RNG.sample(range(1, hi), min(STORED, hi - 1))
        similar.extend({"meme_id": i + 1, "similar_id": (i + offset) % hi + 1, "position": pos}
                       for pos, offset in enumerate(offsets))
    db.execute(insert(ArchiveItem), rows)
    db.execute(insert(MemeTag), links)
    db.execute(insert(SimilarMeme), similar)
    db.commit()
    assert db.scalar(select(func.count()).select_from(ArchiveItem)) == hi, "seed did not land"


def middle_cursor(db, size):
    """The cursor of a visitor who has read half of the pictures."""
    query = SearchQuery.model_validate({"limit": 10})
    ids = db.scalars(select(ArchiveItem.id).where(ArchiveItem.deleted_at.is_(None))
                     .order_by(ArchiveItem.id.desc())).all()
    return token(cursor_key(query, "memes"), ids[size // 2 - 1])


def algorithms(size, cursor):
    """One function per line of the chart. Each checks its answer, because a broken query can be fast."""
    related_ids = cycle(range(1, size + 1, max(1, size // 20)))

    def related(archive):
        result = archive.related(next(related_ids), PageQuery.model_validate({"limit": 10}))
        assert result.total == STORED and len(result.data) == 10
        return result

    def search(archive):
        result = archive.search(SearchQuery.model_validate({"q": WORD, "limit": 50}))
        assert 0 < len(result.data) <= 50 and result.total >= len(result.data)
        return result

    def rank(archive):
        result = archive.search(SearchQuery.model_validate({"sort": "likes", "limit": 10}))
        assert len(result.data) == min(10, size) and result.total == size
        return result

    def paging(archive):
        result = archive.search(SearchQuery.model_validate({"limit": 10, "cursor": cursor}))
        assert len(result.data) == 10 and result.total == size
        return result

    return {"related": related, "search": search, "rank": rank, "paging": paging}


def call(engine, fn):
    """What the website does for one request, without HTTP."""
    start = time.perf_counter()
    with Session(engine) as db, db.begin():
        begin_request(db, write=False)
        fn(Archive(db, ROOT, None)).model_dump_json()
    return (time.perf_counter() - start) * 1000


def measure(engine, fn):
    for _ in range(WARMUP):
        call(engine, fn)
    rounds, pooled = [], []
    for _ in range(ROUNDS):
        samples = [call(engine, fn) for _ in range(CALLS)]
        rounds.append(statistics.median(samples))
        pooled += samples
    return round(statistics.median(pooled), 1), round(min(rounds), 1), round(max(rounds), 1)


def main():
    table: dict[str, list[float]] = {name: [] for name in ("related", "search", "rank", "paging")}
    print(f"{'pictures':>8}  " + "  ".join(f"{name:>17}" for name in table))
    with store(ROOT, revision="head") as engine:
        with Session(engine) as db:
            db.execute(insert(Series), [{"name": name} for name in SERIES])
            db.execute(insert(Tag), [{"name": name} for name in TAGS])
            db.commit()
            series_ids = {name: ident for name, ident in db.execute(select(Series.name, Series.id))}
            tag_ids = {name: ident for name, ident in db.execute(select(Tag.name, Tag.id))}

        done = 0
        for size in SIZES:
            with Session(engine) as db:
                seed(db, done, size, series_ids, tag_ids)
            done = size
            with engine.begin() as conn:
                conn.exec_driver_sql("ANALYZE memes, meme_tags, similar_memes, tags, series")
            with Session(engine) as db:
                cursor = middle_cursor(db, size)

            row = []
            for name, fn in algorithms(size, cursor).items():
                median, lo, hi = measure(engine, fn)
                table[name].append(median)
                row.append(f"{median:5.1f} ({lo}-{hi})")
            print(f"{size:>8}  " + "  ".join(f"{cell:>17}" for cell in row))

        with engine.connect() as conn:
            version = conn.exec_driver_sql("SHOW server_version").scalar()

    result = {"measured": date.today().isoformat(), "database": f"PostgreSQL {version}", "pictures": SIZES, **table}
    lines = ",\n".join(f"  {json.dumps(key)}: {json.dumps(value)}" for key, value in result.items())
    OUT.write_text(f"{{\n{lines}\n}}\n", encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
