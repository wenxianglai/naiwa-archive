"""All real entry points use the same PostgreSQL connection and media directory."""
import os
from pathlib import Path
from unicodedata import normalize

from dotenv import dotenv_values
from sqlalchemy import URL, create_engine, event, inspect
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

PROJECT = Path(__file__).resolve().parents[2]


def setting(name: str, default: str = "") -> str:
    config = dotenv_values(PROJECT / ".env", interpolate=False)
    return os.environ.get(name, config.get(name) or default)


def storage_root() -> Path:
    root = (PROJECT / Path(setting("NAIWA_STORAGE", "storage/postgres")).expanduser()).resolve()
    if (root / "archive.sqlite3").exists():
        raise ValueError("旧 SQLite 图库请保留在原位。请为 PostgreSQL 指定独立的 NAIWA_STORAGE。")
    return root


def database_url() -> URL:
    return URL.create(
        "postgresql+psycopg", username=setting("NAIWA_DB_USER", "naiwa_app"),
        password=setting("NAIWA_DB_PASSWORD") or None, host=setting("NAIWA_DB_HOST", "127.0.0.1"),
        port=int(setting("NAIWA_DB_PORT", "5432")), database=setting("NAIWA_DB_NAME", "naiwa_archive"),
    )


def database() -> Engine:
    return create_engine(database_url(), pool_size=10, max_overflow=20, pool_pre_ping=True,
                         connect_args={"connect_timeout": 5})


def fixture_database(root: Path) -> Engine:
    """Only for isolated Mock and pytest fixtures. Never a fallback for real data."""
    from app.services.search import compact

    root.mkdir(parents=True, exist_ok=True)
    engine = create_engine(URL.create("sqlite", database=str(root / "fixture.sqlite3")),
                           connect_args={"timeout": 15})

    @event.listens_for(engine, "connect")
    def configure(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.create_function("compact", 1, compact, deterministic=True)
        connection.create_function("nfkc", 1, lambda value: normalize("NFKC", value) if value else value,
                                   deterministic=True)
        connection.create_function("strpos", 2, lambda value, term: value.find(term) + 1 if value else 0,
                                   deterministic=True)
        # SQLite 内置的 lower 只转换 ASCII。和提示词一样折叠大小写，词末的 Σ 也能匹配。
        connection.create_function("lower", 1, lambda text: text.casefold() if text is not None else None,
                                   deterministic=True)

    return engine


def check_schema(engine: Engine, *, restore_revision: str | None = None) -> None:
    from app.models import Base
    inspector = inspect(engine)
    columns = {"media_version", "name", "merged_into_id", "media_owner_id", "legacy_likes", "contributor_id"}
    if restore_revision not in ("pg_0008", "pg_0017"):
        columns.add("review_pending")
    if (not set(Base.metadata.tables).issubset(inspector.get_table_names()) or
            not columns <= {c["name"] for c in inspector.get_columns("memes")} or
            not {"custom_avatar", "login_name", "bio", "profile_public", "likes_public"}
            <= {c["name"] for c in inspector.get_columns("users")}):
        raise RuntimeError("请先运行 VS Code task「Naiwa: Migrate Database」或 python -m alembic upgrade head")


def coordinate_votes(db: Session) -> None:
    """Take the shared side of lock_writes before any account or picture row lock."""
    if db.get_bind().dialect.name == "postgresql":
        db.connection().exec_driver_sql("SELECT pg_advisory_xact_lock_shared(3018751)")


def begin_request(db: Session, *, write: bool) -> None:
    if db.get_bind().dialect.name == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")
    elif not write:
        # Pagination, labels and liked_ids must agree, even during an admin edit.
        db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
