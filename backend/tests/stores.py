"""Per-test databases. Never migrate, seed or truncate the default schema."""
from contextlib import contextmanager
import os
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.schema import CreateSchema, DropSchema

from app.database import database, database_url, fixture_database
from app.models import Base


@contextmanager
def store(root: Path, *, revision="head"):
    if os.getenv("NAIWA_TEST_POSTGRES") != "1":
        engine = fixture_database(root)
        try:
            with engine.begin() as conn:
                # sqlite3's legacy mode does not start a transaction for DDL.
                driver = conn.connection.driver_connection
                assert driver is not None
                if not driver.in_transaction:
                    conn.exec_driver_sql("BEGIN")
                Base.metadata.create_all(conn)
            yield engine
        finally:
            engine.dispose()
        return

    schema = "naiwa_test_" + uuid4().hex
    owner = database()
    engine = create_engine(database_url(), connect_args={"options": f"-csearch_path={schema}"})
    try:
        with owner.begin() as conn:
            conn.execute(CreateSchema(schema))
        try:
            with engine.connect() as conn:
                if conn.exec_driver_sql("SELECT current_schema()").scalar() != schema:
                    raise RuntimeError("Test schema not selected")
                conn.rollback()
                config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
                config.attributes["connection"] = conn
                command.upgrade(config, revision)
            yield engine
        finally:
            engine.dispose()
            with owner.begin() as conn:
                conn.execute(DropSchema(schema, cascade=True))
    finally:
        owner.dispose()


def record_scan(root, digest, issues=()):
    import json
    from scripts.restore_images import REPORT_VERSION

    folder = root / ".restore"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{digest}.json").write_text(json.dumps({"version": REPORT_VERSION, "issues": issues}))
