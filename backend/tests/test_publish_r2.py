from io import BytesIO
from unittest.mock import Mock

import pytest

from app.database import fixture_database
from app.models import Base
from app.services.images import placeholder
from app.services.ingest import Metadata, ingest
from scripts.publish_r2 import publish


@pytest.mark.parametrize("staged", [False, True])
@pytest.mark.parametrize("failed", [False, True])
def test_publish_keeps_queue_time_until_completion(tmp_path, staged, failed):
    queued_at = "2026-12-30 11:00:00"
    raw = placeholder(1, "original")[0]
    engine = fixture_database(tmp_path)
    try:
        Base.metadata.create_all(engine)
        item_id = ingest(raw, Metadata(), tmp_path, engine).id
        with engine.begin() as conn:
            conn.exec_driver_sql("ATTACH DATABASE ':memory:' AS naiwa_ops")
            sqlite = conn.connection.driver_connection
            assert sqlite is not None
            sqlite.create_function("now", 0, lambda: "2026-12-30 12:00:00")
            conn.exec_driver_sql("""
                CREATE TABLE naiwa_ops.publish (
                    meme_id INTEGER PRIMARY KEY, digest TEXT NOT NULL,
                    staged BOOLEAN NOT NULL, queued_at TEXT NOT NULL
                )
            """)
            conn.exec_driver_sql("""
                INSERT INTO naiwa_ops.publish (meme_id, digest, staged, queued_at)
                SELECT id, sha256, ?, ? FROM memes WHERE id = ?
            """, (staged, queued_at, item_id))

        client = Mock()
        client.get_object.return_value = {"Body": BytesIO(raw)}
        if failed:
            client.put_object.side_effect = TimeoutError

        assert publish(engine, client, "test-bucket", None if staged else tmp_path, 1) == int(failed)
        assert client.put_object.called

        with engine.connect() as conn:
            queue = conn.exec_driver_sql("SELECT staged, queued_at FROM naiwa_ops.publish").all()
        assert queue == ([] if staged and not failed else [(staged or not failed, queued_at)])
    finally:
        engine.dispose()


@pytest.mark.parametrize("stage", [False, True])
def test_empty_queue_does_not_create_storage_client(tmp_path, monkeypatch, stage):
    engine = fixture_database(tmp_path)
    factory = Mock(side_effect=AssertionError("no R2 client needed"))
    monkeypatch.setattr("scripts.publish_r2.storage_client", factory)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("ATTACH DATABASE ':memory:' AS naiwa_ops")
            conn.exec_driver_sql("CREATE TABLE naiwa_ops.publish (meme_id INTEGER, digest TEXT, staged BOOLEAN)")
            # Jobs for the other half of the pipeline must not wake this one.
            conn.exec_driver_sql("INSERT INTO naiwa_ops.publish VALUES (1, 'pending', ?)", (stage,))
        assert publish(engine, None, "test-bucket", tmp_path if stage else None, 100) == 0
        factory.assert_not_called()
    finally:
        engine.dispose()
