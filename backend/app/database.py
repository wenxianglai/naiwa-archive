"""Database and media always live under the same archive root."""
import os
from pathlib import Path

from sqlalchemy import URL, create_engine, event
from sqlalchemy.engine import Engine


def storage_root() -> Path:
    default = Path(__file__).resolve().parents[2] / "storage"
    return Path(os.environ.get("NAIWA_STORAGE") or default).expanduser().resolve()


def database(root: Path) -> Engine:
    engine = create_engine(
        URL.create("sqlite", database=str(root / "archive.sqlite3")),
        connect_args={"timeout": 15},
    )

    @event.listens_for(engine, "connect")
    def configure(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.create_function("casefold", 1, lambda s: (s or "").casefold(), deterministic=True)

    return engine
