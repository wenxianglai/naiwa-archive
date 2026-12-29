import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, inspect

from tests.stores import store


def create_legacy_pg0007_throttles(conn: Connection) -> None:
    conn.exec_driver_sql("""
        CREATE TABLE auth_throttles (
            bucket_hash varchar(64) PRIMARY KEY,
            attempts integer NOT NULL,
            expires_at timestamptz NOT NULL
        )
    """)
    conn.exec_driver_sql("CREATE INDEX ix_auth_throttles_expires_at ON auth_throttles (expires_at)")
    conn.exec_driver_sql("INSERT INTO auth_throttles VALUES ('legacy', 3, '2035-01-01 00:00:00+00')")


@pytest.mark.skipif(os.getenv("NAIWA_TEST_POSTGRES") != "1", reason="需要 PostgreSQL 迁移环境")
def test_upgrade_legacy_pg0007_preserves_throttles_and_restores_duplicate_review(tmp_path):
    with store(tmp_path, revision="pg_0006") as engine, engine.begin() as conn:
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        config.attributes["connection"] = conn

        create_legacy_pg0007_throttles(conn)
        command.stamp(config, "pg_0007")
        assert not inspect(conn).has_table("duplicate_candidates")

        command.upgrade(config, "pg_0011")

        assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "pg_0011"
        assert conn.exec_driver_sql("""
            SELECT attempts FROM auth_throttles
            WHERE bucket_hash = 'legacy' AND expires_at = '2035-01-01 00:00:00+00'
        """).scalar_one() == 3
        schema = inspect(conn)
        assert schema.has_table("duplicate_candidates")
        assert any(
            key["constrained_columns"] == ["candidate_id"]
            and key["referred_table"] == "duplicate_candidates"
            and key["referred_columns"] == ["id"]
            for key in schema.get_foreign_keys("meme_merges")
        )
        assert {"custom_avatar", "login_name"} <= {col["name"] for col in schema.get_columns("users")}
