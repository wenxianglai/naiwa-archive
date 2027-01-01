"""Exercise both SQLite Demo and the real migration path in private PostgreSQL schemas."""
from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import inspect, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import check_schema
from app.models import ArchiveItem as Item
from tests.stores import store


def test_static_upgrade_and_guarded_downgrade(tmp_path):
    with store(tmp_path, revision="pg_0019") as engine, engine.connect() as conn:
        with conn.begin():
            conn.exec_driver_sql("INSERT INTO users (username, password_hash) VALUES ('admin', '!')")
            for n, ext in enumerate(("jpg", "png"), start=1):
                conn.execute(text("""
                    INSERT INTO memes (sha256, extension, width, height, file_size, likes, media_version)
                    VALUES (:sha, :ext, 200, 200, 52, 1, :version)
                """), {"sha": str(n) * 64, "ext": ext, "version": "a" * 32 if n == 1 else None})
                conn.execute(text("INSERT INTO user_likes (user_id, meme_id) VALUES (1, :n)"), {"n": n})
            conn.exec_driver_sql("UPDATE memes SET media_owner_id=1 WHERE id=2")
        pg = conn.dialect.name == "postgresql"
        if pg:
            with pytest.raises(RuntimeError, match="Migrate Database"):
                check_schema(engine)
            check_schema(engine, restore_revision="pg_0019")
            config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            config.attributes["connection"] = conn
            command.upgrade(config, "head")
        check_schema(engine)
        with Session(engine) as session:
            rows = session.scalars(select(Item).order_by(Item.id)).all()
            assert [(r.id, r.sha256, r.likes, r.frame_count, r.duration_ms, r.media_type, r.animated)
                    for r in rows] == [(i, str(i) * 64, 1, 1, None, "static", False) for i in (1, 2)]
            assert rows[0].media_key("320") == f"original/1-{'a' * 32}.jpg"
            assert rows[1].media_key("640") == "original/1.png"
            assert session.execute(text("SELECT meme_id FROM user_likes ORDER BY meme_id")).scalars().all() == [1, 2]
        if pg:
            command.downgrade(config, "pg_0019")
            with conn.begin():
                assert "frame_count" not in {c["name"] for c in inspect(conn).get_columns("memes")}
            command.upgrade(config, "head")
        with conn.begin():
            conn.execute(update(Item).where(Item.id == 2).values(extension="gif", frame_count=2, duration_ms=0))
        if pg:
            with pytest.raises(RuntimeError, match="GIF"):
                command.downgrade(config, "pg_0019")
            with conn.begin():
                assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "pg_0020"
                assert conn.scalar(select(Item.frame_count).where(Item.id == 2)) == 2
        with Session(engine) as session:
            animated = session.get_one(Item, 2)
            assert (animated.media_type, animated.animated) == ("gif", True)
            assert animated.media_key("320") == "320/1.png"
            assert animated.media_key("original") == "original/1.gif"
            assert animated.r2_key("640") == f"archive/{'2' * 64}/640.png"


def test_archive_constraints(tmp_path):
    with store(tmp_path) as engine, engine.connect() as conn:
        with conn.begin():
            conn.exec_driver_sql("""
                INSERT INTO memes (sha256, extension, width, height, file_size, frame_count, duration_ms)
                VALUES ('a', 'gif', 1000, 1000, 10485760, 100, 30000)
            """)
        invalid: list[dict[str, object]] = [
            dict(extension="jpg"), dict(extension="bmp", frame_count=1, duration_ms=None),
            dict(extension="png", duration_ms=None), dict(extension="jpg", frame_count=1),
            dict(frame_count=0), dict(frame_count=101), dict(width=1, frame_count=301),
            dict(width=1921, frame_count=1), dict(height=1921, frame_count=1),
            dict(file_size=10485761), dict(duration_ms=None), dict(duration_ms=-1), dict(duration_ms=30001),
        ]
        for changes in invalid:
            with pytest.raises(IntegrityError), conn.begin():
                conn.execute(update(Item).values(**changes))
        with conn.begin():
            conn.execute(update(Item).values(frame_count=1, duration_ms=0))
        with Session(engine) as session:
            row = session.get_one(Item, 1)
            assert row.media_type == "gif" and not row.animated


def test_legacy_export_rejects_incompatible_history_and_queue(tmp_path):
    from scripts import migration
    from tests.gif_samples import gif_bytes

    (tmp_path / "original").mkdir()
    (tmp_path / "original/1.gif").write_bytes(gif_bytes())
    with pytest.raises(ValueError, match="GIF"):
        list(migration.originals(tmp_path, [], {}))
    queue = tmp_path / "inbox"
    queue.mkdir()
    (queue / "one.GIF").write_bytes(gif_bytes())
    with pytest.raises(ValueError, match="GIF"):
        list(migration.queue_files(queue, set(), include_rejected=False))
