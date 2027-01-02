import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from struct import pack

import pytest
from PIL import Image
from sqlalchemy.orm import Session

from app.models import ArchiveItem
from app.services import explore_neighbors
from app.services.explore_neighbors import ExploreIndex
from tests.stores import store


def gallery(engine, count):
    with Session(engine) as db, db.begin():
        db.add_all(ArchiveItem(id=i, sha256=str(i), extension="png", width=640, height=400, file_size=100)
                   for i in range(1, count + 1))


def populate(cache, rows):
    with closing(sqlite3.connect(cache)) as db:
        db.execute("CREATE TABLE pictures (name TEXT, version TEXT, theme BLOB)")
        db.executemany("INSERT INTO pictures VALUES (?, ?, ?)", rows)
        db.commit()


@pytest.mark.parametrize("wrong_id", ["other", None])
def test_mismatched_digest_does_not_poison_recovery(tmp_path, wrong_id):
    primary, backup = tmp_path / "primary.db", tmp_path / "recovery.db"
    rows = [(str(i), str(i), "v1", pack("9f", *(i == j for j in range(1, 10)))) for i in range(1, 10)]
    with store(tmp_path) as engine:
        gallery(engine, 9)
        with closing(sqlite3.connect(primary)) as db:
            db.execute("CREATE TABLE pictures (id TEXT, name TEXT, version TEXT, theme BLOB)")
            db.executemany("INSERT INTO pictures VALUES (?, ?, ?, ?)", rows)
            db.commit()
            index = ExploreIndex(primary, backup)
            assert index.get(engine, tmp_path) == ({}, 9, 9)
            saved = backup.read_bytes()
            db.execute("UPDATE pictures SET id=?, theme=? WHERE name='2'", (wrong_id, rows[0][3]))
            db.commit()
        assert ExploreIndex(primary).get(engine, tmp_path) == ({}, 9, 8)
        assert index.get(engine, tmp_path) == ({}, 9, 9)
        assert backup.read_bytes() == saved
        primary.unlink()
        assert ExploreIndex(primary, backup).get(engine, tmp_path) == ({}, 9, 9)


@pytest.mark.parametrize("state", ["absent", "broken", "partial", "mixed", "invalid"])
def test_recover_complete_model_after_restart_without_changing_primary(tmp_path, state):
    primary, backup = tmp_path / "features.db", tmp_path / "snapshot" / "recovery.db"
    unit = pack("ff", 1, 0)
    rows = [("1", "v1", unit), ("2", "v1", unit), ("3", "v1", pack("ff", 0, 1))]
    populate(primary, rows)
    with store(tmp_path) as engine:
        gallery(engine, 3)
        expected = ({2: [1]}, 3, 3)
        assert ExploreIndex(primary, backup).get(engine, tmp_path) == expected
        saved = backup.read_bytes()
        primary.unlink()
        if state == "broken":
            primary.write_bytes(b"broken")
        elif state == "partial":
            populate(primary, rows[1:])
        elif state == "mixed":
            populate(primary, [("1", "v2", unit), *rows[1:]])
        elif state == "invalid":
            populate(primary, [("1", "v1", b"invalid"), *rows[1:]])
        before = primary.read_bytes() if primary.exists() else None
        assert ExploreIndex(primary, backup).get(engine, tmp_path) == expected
        assert (primary.read_bytes() if primary.exists() else None) == before
        assert backup.read_bytes() == saved


def test_snapshot_tracks_content_not_reused_ids_and_refreshes_live(tmp_path):
    primary, backup = tmp_path / "features.db", tmp_path / "recovery.db"
    unit = pack("ff", 1, 0)
    index = ExploreIndex(primary, backup)
    with store(tmp_path) as engine:
        gallery(engine, 2)
        assert index.get(engine, tmp_path) == ({}, 2, 0)
        populate(backup, [("1", "v1", unit), ("2", "v1", unit)])
        assert index.get(engine, tmp_path) == ({2: [1]}, 2, 2)
        with Session(engine) as db, db.begin():
            db.get_one(ArchiveItem, 2).sha256 = "new"
        assert index.get(engine, tmp_path) == ({}, 2, 1)
        populate(primary, [("1", "v2", unit), ("new", "v2", pack("ff", 0, 1))])
        assert index.get(engine, tmp_path) == ({}, 2, 2)
        primary.unlink()
        assert ExploreIndex(primary, backup).get(engine, tmp_path) == ({}, 2, 2)


def test_cannot_publish_snapshot_still_serves_complete_index(tmp_path):
    primary = tmp_path / "features.db"
    populate(primary, [(str(i), "v1", pack("ff", 1, 0)) for i in [1, 2]])
    before = primary.read_bytes()
    with store(tmp_path) as engine:
        gallery(engine, 2)
        for backup in (primary, primary / "recovery.db"):
            assert ExploreIndex(primary, backup).get(engine, tmp_path) == ({2: [1]}, 2, 2)
    assert primary.read_bytes() == before


def test_only_current_visible_pictures_even_when_ids_are_reused(tmp_path):
    cache = tmp_path / "features.db"
    populate(cache, [(str(i), "v1", pack("ff", 1, 0)) for i in range(1, 6)])
    index = ExploreIndex(cache)
    with store(tmp_path) as engine:
        gallery(engine, 4)
        assert index.get(engine, tmp_path) == ({2: [1], 3: [1, 2], 4: [1, 2, 3]}, 4, 4)
        with Session(engine) as db, db.begin():
            db.get_one(ArchiveItem, 3).deleted_at = datetime.now(timezone.utc)
            db.get_one(ArchiveItem, 4).merged_into_id = 1
        assert index.get(engine, tmp_path) == ({2: [1]}, 2, 2)
        with Session(engine) as db, db.begin():
            db.get_one(ArchiveItem, 2).sha256 = "replacement"
        assert index.get(engine, tmp_path) == ({}, 2, 1)


def test_replacing_static_images_with_gifs_drops_stale_pairs_and_skips_empty_cache(tmp_path, monkeypatch):
    cache, recovery = tmp_path / "features.db", tmp_path / "backup.db"
    unit = pack("ff", 1, 0)
    populate(cache, [(str(i), "v1", unit) for i in range(1, 5)])
    index = ExploreIndex(cache, recovery)
    with store(tmp_path) as engine:
        gallery(engine, 4)
        assert index.get(engine, tmp_path)[1:] == (4, 4)
        recovery.unlink()
        with Session(engine) as db, db.begin():
            # Even a cache entry for the exact digest must not let a GIF participate.
            for i, frames in ((3, 1), (4, 2)):
                item = db.get_one(ArchiveItem, i)
                item.extension, item.frame_count, item.duration_ms = "gif", frames, 80
        assert index.get(engine, tmp_path) == ({2: [1]}, 2, 2)
        with closing(sqlite3.connect(recovery)) as saved:
            assert set(saved.execute("SELECT name FROM pictures")) == {("1",), ("2",)}
        cache.unlink()
        assert index.get(engine, tmp_path) == ({2: [1]}, 2, 2)

        with Session(engine) as db, db.begin():
            for i in (1, 2):
                db.get_one(ArchiveItem, i).deleted_at = datetime.now(timezone.utc)
        monkeypatch.setattr(explore_neighbors, "_features", lambda *_: pytest.fail("no static pictures"))
        assert index.snapshot(engine, tmp_path, rebuilding=True) == (({}, 0, 0), None)


def test_newest_gif_is_skipped_in_progress_and_preview_fallback(tmp_path, monkeypatch):
    recovery = tmp_path / "recovery.db"
    index = ExploreIndex(tmp_path / "cache.db", recovery)
    opened = []
    monkeypatch.setattr(explore_neighbors, "_preview", lambda path: opened.append(path.name))
    with store(tmp_path) as engine:
        gallery(engine, 4)
        with Session(engine) as db, db.begin():
            for i in (2, 4):
                item = db.get_one(ArchiveItem, i)
                item.extension, item.duration_ms = "gif", 80
        assert index.snapshot(engine, tmp_path) == (({}, 2, 0), None)
        assert sorted(opened) == ["1.png", "3.png"]
        populate(recovery.with_suffix(".building.db"), [(str(i), "v1", pack("ff", 1, 0)) for i in (2, 3, 4)])
        assert index.snapshot(engine, tmp_path, rebuilding=True) == (({}, 2, 1), [3])


def test_pair_threshold_includes_boundary_across_batches(tmp_path):
    cache = tmp_path / "features.db"
    rows = [(str(i), "v1", pack("fff", 0, 0, 1)) for i in range(2, 257)]
    populate(cache, rows + [("1", "v1", pack("fff", 1, 0, 0)),
                            ("257", "v1", pack("fff", .6, .8, 0)),
                            ("258", "v1", pack("fff", 0, 1, 0))])
    with store(tmp_path) as engine:
        gallery(engine, 258)
        pairs, total, matched = ExploreIndex(cache).get(engine, tmp_path)
    assert total == matched == 258
    assert pairs[257] == [1]
    assert pairs[258] == [257]


def test_keep_valid_features_and_separate_models_and_dimensions(tmp_path):
    cache = tmp_path / "features.db"
    unit = pack("ff", 1, 0)
    populate(cache, [
        ("1", "v1", unit), ("2", "v1", unit), ("3", "v2", unit), ("4", "v2", unit),
        ("1", "v3", unit), ("2", "v3", unit), ("5", "v1", pack("fff", 1, 0, 0)),
        ("6", "v1", b"x"), ("7", "v1", pack("ff", float("nan"), 0)),
        ("8", "v1", pack("ff", 2, 0)), ("9", "v1", None), ("10", None, unit),
    ])
    with store(tmp_path) as engine:
        gallery(engine, 10)
        assert ExploreIndex(cache).get(engine, tmp_path) == ({2: [1], 4: [3]}, 10, 5)


def test_previews_only_supplement_incomparable_features(tmp_path):
    cache = tmp_path / "features.db"
    index = ExploreIndex(cache)
    previews = tmp_path / "320"
    previews.mkdir()
    for i, gray in enumerate([0, 12, 13, 255], 1):
        Image.new("RGB", (32, 20), (gray,) * 3).save(previews / f"{i}.png")
    (previews / "5.png").write_bytes(b"broken")
    with store(tmp_path) as engine:
        gallery(engine, 6)
        assert index.get(engine, tmp_path) == ({2: [1], 3: [2]}, 6, 0)
        assert not cache.exists()
        cache.write_bytes(b"broken")
        assert index.get(engine, tmp_path) == ({2: [1], 3: [2]}, 6, 0)
        cache.unlink()
        populate(cache, [("1", "a", pack("ff", 1, 0)), ("2", "a", pack("ff", 0, 1)),
                         ("3", "b", pack("ff", 1, 0)), ("4", "a", pack("ff", 1, 0))])
        assert index.get(engine, tmp_path) == ({3: [2], 4: [1]}, 6, 4)


def test_mislabeled_gif_preview_is_never_compared(tmp_path):
    with Image.new("RGB", (16, 16), "red") as sample:
        sample.save(tmp_path / "1.png", format="GIF")
    assert explore_neighbors._preview(tmp_path / "1.png") is None


def test_new_embeddings_in_wal_invalidate_cached_result(tmp_path):
    cache = tmp_path / "features.db"
    index = ExploreIndex(cache)
    with store(tmp_path) as engine, closing(sqlite3.connect(cache)) as db:
        gallery(engine, 2)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE pictures (name TEXT, version TEXT, theme BLOB)")
        assert index.get(engine, tmp_path) == ({}, 2, 0)
        db.executemany("INSERT INTO pictures VALUES (?, 'v1', ?)", [(str(i), pack("ff", 1, 0)) for i in [1, 2]])
        db.commit()
        assert index.get(engine, tmp_path) == ({2: [1]}, 2, 2)


def test_retry_locked_cache_after_writer_releases_it(tmp_path):
    cache = tmp_path / "features.db"
    populate(cache, [(str(i), "v1", pack("ff", 1, 0)) for i in [1, 2]])
    index = ExploreIndex(cache)
    with store(tmp_path) as engine, closing(sqlite3.connect(cache)) as db:
        gallery(engine, 2)
        db.execute("BEGIN EXCLUSIVE")
        assert index.get(engine, tmp_path) == ({}, 2, 0)
        db.rollback()
        assert index.get(engine, tmp_path) == ({2: [1]}, 2, 2)


def test_parallel_requests_share_preview_reads_until_replacement(tmp_path, monkeypatch):
    index = ExploreIndex(tmp_path / "features.db")
    previews = tmp_path / "320"
    previews.mkdir()
    for i in [1, 2]:
        Image.new("RGB", (32, 20), "black").save(previews / f"{i}.png")
    opened = []
    original = Image.open

    def record(path):
        opened.append(path.name)
        return original(path)

    monkeypatch.setattr(Image, "open", record)
    with store(tmp_path) as engine, ThreadPoolExecutor(4) as pool:
        gallery(engine, 2)
        results = list(pool.map(lambda _: index.get(engine, tmp_path), range(4)))
        assert results == [({2: [1]}, 2, 0)] * 4
        assert sorted(opened) == ["1.png", "2.png"]
        Image.new("RGB", (32, 20), "white").save(previews / "2.png")
        with Session(engine) as db, db.begin():
            db.get_one(ArchiveItem, 2).sha256 = "replacement"
        assert index.get(engine, tmp_path) == ({}, 2, 0)
        assert sorted(opened) == ["1.png", "2.png", "2.png"]


def test_retry_missing_preview_without_restarting(tmp_path):
    index = ExploreIndex(tmp_path / "features.db")
    previews = tmp_path / "320"
    previews.mkdir()
    with store(tmp_path) as engine:
        gallery(engine, 2)
        Image.new("RGB", (32, 20), "red").save(previews / "1.png")
        assert index.get(engine, tmp_path) == ({}, 2, 0)
        Image.new("RGB", (32, 20), "red").save(previews / "2.png")
        assert index.get(engine, tmp_path) == ({2: [1]}, 2, 0)


def test_retry_uses_current_gallery_until_progress_covers_newest_pictures(tmp_path):
    recovery = tmp_path / "explore-features.db"
    progress = recovery.with_suffix(".building.db")
    index = ExploreIndex(tmp_path / "primary.db", recovery)
    unit = pack("ff", 1, 0)
    previews = tmp_path / "320"
    previews.mkdir()
    for i in (1, 2):
        Image.new("RGB", (32, 32), "red").save(previews / f"{i}.png")
    with store(tmp_path) as engine:
        gallery(engine, 3)  # 缺一张缩略图也能浏览全部图片。
        assert index.snapshot(engine, tmp_path) == (({2: [1]}, 3, 0), None)
        assert index.snapshot(engine, tmp_path, rebuilding=True) == (({2: [1]}, 3, 0), None)
        with Session(engine) as db, db.begin():
            db.get_one(ArchiveItem, 1).deleted_at = datetime.now(timezone.utc)
        assert index.snapshot(engine, tmp_path, rebuilding=True) == (({}, 2, 0), None)

        # 过期进度漏掉了最新图片，按它排版会让首屏为空。
        populate(progress, [("1", "v1", unit), ("2", "v1", unit)])
        assert index.snapshot(engine, tmp_path, rebuilding=True) == (({}, 2, 0), None)
        progress.unlink()
        populate(progress, [("3", "v1", unit)])
        assert index.snapshot(engine, tmp_path, rebuilding=True) == (({}, 2, 1), [3])


@pytest.mark.parametrize("replaced", [18, 16])
def test_replacement_after_first_batch_falls_back_until_progress_catches_up(tmp_path, replaced):
    recovery = tmp_path / "explore-features.db"
    progress = recovery.with_suffix(".building.db")
    index = ExploreIndex(tmp_path / "primary.db", recovery)
    previews = tmp_path / "320"
    previews.mkdir()
    for i in range(1, 19):
        Image.new("RGB", (32, 32), (15 * (i - 1),) * 3).save(previews / f"{i}.png")

    def publish(count, *, current=False):
        batch = tmp_path / "next.db"
        populate(batch, [("new" if current and i == replaced else str(i), "v1", pack("ff", 1, 0))
                         for i in range(18, 18 - count, -1)])
        batch.replace(progress)

    with store(tmp_path) as engine:
        gallery(engine, 18)
        assert index.snapshot(engine, tmp_path) == (({}, 18, 0), None)
        publish(6)
        (pairs, total, matched), ready = index.snapshot(engine, tmp_path, rebuilding=True)
        assert (total, matched, ready) == (18, 6, [18, 17, 16, 15, 14, 13])
        assert pairs[replaced] == list(range(13, replaced))

        # 新图只与 1 号缩略图相似。已有进度和下一批进度都还指向换图前的摘要。
        Image.new("RGB", (32, 32), "black").save(previews / f"{replaced}.png")
        with Session(engine) as db, db.begin():
            db.get_one(ArchiveItem, replaced).sha256 = "new"
        expected = (({replaced: [1]}, 18, 0), None)
        assert index.snapshot(engine, tmp_path, rebuilding=True) == expected
        publish(16)
        assert index.snapshot(engine, tmp_path, rebuilding=True) == expected

        publish(16, current=True)
        assert index.snapshot(engine, tmp_path, rebuilding=True)[1] == list(range(18, 2, -1))


def test_previews_compare_visible_pixels_on_transparent_images(tmp_path):
    index = ExploreIndex(tmp_path / "features.db")
    previews = tmp_path / "320"
    previews.mkdir()
    for i, (x, color) in enumerate([(0, 0), (16, 0), (0, 255)], 1):
        image = Image.new("RGBA", (32, 20), (color, color, color, 0))
        image.paste((0, 0, 0, 255), (x, 0, x + 16, 20))
        image.save(previews / f"{i}.png")
    with store(tmp_path) as engine:
        gallery(engine, 3)
        assert index.get(engine, tmp_path) == ({3: [1]}, 3, 0)


def test_small_originals_respect_display_orientation(tmp_path):
    index = ExploreIndex(tmp_path / "features.db")
    folder = tmp_path / "original"
    folder.mkdir()
    for i, box in enumerate([(0, 0, 128, 256), (0, 0, 256, 128)], 1):
        image = Image.new("RGB", (256, 256), "white")
        image.paste((0, 0, 0), box)
        exif = Image.Exif()
        exif[274] = 6 if i == 1 else 1
        image.save(folder / f"{i}.jpg", exif=exif)
    with store(tmp_path) as engine:
        with Session(engine) as db, db.begin():
            db.add_all(ArchiveItem(id=i, sha256=str(i), extension="jpg", width=256, height=256, file_size=100)
                       for i in [1, 2])
        assert index.get(engine, tmp_path) == ({2: [1]}, 2, 0)
