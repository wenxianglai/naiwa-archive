from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import func, inspect, insert, select, update
from sqlalchemy.exc import IntegrityError

from app.database import check_schema
from app.models import ArchiveItem
from tests.stores import store


def test_review_upgrade_keeps_existing_images_and_requires_hiding(tmp_path):
    with store(tmp_path, revision="pg_0017") as engine, engine.connect() as db:
        with db.begin():
            db.execute(insert(ArchiveItem).values(
                sha256="1" * 64, extension="jpg", width=640, height=480, file_size=100,
            ))

        postgres = db.dialect.name == "postgresql"
        if postgres:
            with pytest.raises(RuntimeError, match="Migrate Database"):
                check_schema(engine)
            check_schema(engine, restore_revision="pg_0017")
            config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            config.attributes["connection"] = db
            command.upgrade(config, "pg_0019")
            check_schema(engine)

        with db.begin():
            assert db.scalar(select(ArchiveItem.review_pending)) is False
            indexes = inspect(db).get_indexes("memes")
            rank = next(i for i in indexes if i["name"] == "ix_memes_visible_rank")
            assert rank["column_names"] == ["likes", "id"]
            if postgres:
                where = rank["dialect_options"]["postgresql_where"]
                assert "deleted_at IS NULL" in where and "merged_into_id IS NULL" in where

        with pytest.raises(IntegrityError), db.begin():
            db.execute(update(ArchiveItem).values(review_pending=True))
        with db.begin():
            db.execute(update(ArchiveItem).values(deleted_at=func.now(), review_pending=True))
            assert db.scalar(select(ArchiveItem.id).where(ArchiveItem.visible())) is None

        if postgres:
            with pytest.raises(RuntimeError, match="仍有图片待复审"):
                command.downgrade(config, "pg_0017")
            assert db.scalar(select(ArchiveItem.review_pending)) is True
