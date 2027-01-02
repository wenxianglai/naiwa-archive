import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from struct import pack

from sqlalchemy.orm import Session

from app.models import ArchiveItem
from scripts.explore_neighbors import export, neighbors
from tests.stores import store


def test_export_only_pairs_current_visible_pictures(tmp_path):
    cache = tmp_path / "features.db"
    output = tmp_path / "pairs.json"
    with closing(sqlite3.connect(cache)) as conn:
        conn.execute("CREATE TABLE pictures (name TEXT, version TEXT, theme BLOB)")
        conn.executemany("INSERT INTO pictures VALUES (?, ?, ?)", [
            (str(i), "old" if i == 5 else "current", pack("ff", 1, 0)) for i in range(1, 10)
        ])
        conn.commit()
    with store(tmp_path) as engine:
        with Session(engine) as db, db.begin():
            for i in range(1, 7):
                db.add(ArchiveItem(id=i, sha256=str(i) if i != 6 else "replacement", extension="jpg",
                                   width=10, height=10, file_size=100,
                                   deleted_at=datetime.now(timezone.utc) if i == 3 else None,
                                   merged_into_id=1 if i == 4 else None))
            # A stale feature cache must not supply neighbors for a GIF, even a single-frame one.
            for i, frames in ((7, 1), (8, 2)):
                db.add(ArchiveItem(id=i, sha256=str(i), extension="gif", frame_count=frames, duration_ms=80,
                                   width=10, height=10, file_size=100))
        export(engine, cache, "current", output)
        assert json.loads(output.read_text("utf8")) == {"2": [1]}
        export(engine, cache, "missing", output)
        assert json.loads(output.read_text("utf8")) == {}


def test_gif_only_library_clears_old_pairs_without_opening_model_cache(tmp_path):
    output = tmp_path / "pairs.json"
    output.write_text('{"2":[1]}', encoding="utf8")
    with store(tmp_path) as engine:
        with Session(engine) as db, db.begin():
            for frames in (1, 2):
                db.add(ArchiveItem(id=frames, sha256=str(frames), extension="gif", frame_count=frames,
                                   duration_ms=80, width=10, height=10, file_size=100))
        export(engine, tmp_path / "absent.db", "current", output)
    assert json.loads(output.read_text("utf8")) == {}


def test_pair_threshold_includes_boundary_across_batches():
    features = {i: pack("fff", 0, 0, 1) for i in range(2, 257)}
    features[1] = pack("fff", 1, 0, 0)
    features[257] = pack("fff", .6, .8, 0)
    features[258] = pack("fff", 0, 1, 0)
    pairs = neighbors(features)
    assert pairs[257] == [1]
    assert pairs[258] == [257]
