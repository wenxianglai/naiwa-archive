"""A failed fixture setup must not leave a partial SQLite schema."""
import pytest
from sqlalchemy import event, inspect

from app.database import fixture_database
from app.models import Base
from tests.stores import store


def test_sqlite_schema_rollback_and_retry(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIWA_TEST_POSTGRES", "0")

    def interrupt(metadata, connection, **kwargs):
        assert inspect(connection).get_table_names()
        raise RuntimeError("interrupted schema setup")

    event.listen(Base.metadata, "after_create", interrupt)
    try:
        with pytest.raises(RuntimeError, match="interrupted schema setup"), store(tmp_path):
            pytest.fail("an unfinished store was handed to the test")
    finally:
        event.remove(Base.metadata, "after_create", interrupt)

    # Observe both outcomes from a separate connection pool.
    observer = fixture_database(tmp_path)
    try:
        assert inspect(observer).get_table_names() == []
        with store(tmp_path):
            assert set(inspect(observer).get_table_names()) == set(Base.metadata.tables)
    finally:
        observer.dispose()
