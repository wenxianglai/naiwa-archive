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
    tls = setting("NAIWA_DB_SSLMODE")
    query = {"sslmode": tls} if tls else {}
    if ca := setting("NAIWA_DB_SSLROOTCERT"):
        query["sslrootcert"] = ca
    return URL.create(
        "postgresql+psycopg", username=setting("NAIWA_DB_USER", "naiwa_app"),
        password=setting("NAIWA_DB_PASSWORD") or None, host=setting("NAIWA_DB_HOST", "127.0.0.1"),
        port=int(setting("NAIWA_DB_PORT", "5432")), database=setting("NAIWA_DB_NAME", "naiwa_archive"),
        query=query,
    )


def database() -> Engine:
    if setting("NAIWA_PRODUCTION") == "1":
        return create_engine(database_url(), pool_size=3, max_overflow=1, pool_timeout=3,
                             pool_pre_ping=True, pool_recycle=600,
                             connect_args={"connect_timeout": 5, "prepare_threshold": None})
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
    required = set(Base.metadata.tables)
    columns = {"memes": {"media_version", "name", "merged_into_id", "media_owner_id", "legacy_likes"}}
    if restore_revision == "pg_0008":
        required.remove("auth_throttles")
    if restore_revision not in ("pg_0008", "pg_0009"):
        columns["users"] = {"custom_avatar", "login_name"}
    if restore_revision in ("pg_0008", "pg_0009", "pg_0011"):
        required.difference_update(("comments", "comment_votes", "notifications", "submissions"))
    else:
        columns["memes"].add("contributor_id")
        if restore_revision != "pg_0017":
            columns["memes"].add("review_pending")
        columns["users"].update(("bio", "profile_public", "likes_public"))
        columns["comments"] = {"reason"}
        columns["notifications"] = {"liker_id", "liked_meme_id", "liked_comment_id",
                                    "review_comment_id", "review_submission_id"}
    if restore_revision in (None, "pg_0020"):
        columns["users"].add("restrictions")
        columns["submissions"] = {"activity_hidden"}
    if not required.issubset(inspector.get_table_names()) or any(
        not fields <= {c["name"] for c in inspector.get_columns(table)} for table, fields in columns.items()
    ):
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


def begin_api_request(db: Session, *, write: bool) -> None:
    """Limit each public API transaction, leaving imports and migrations unaffected."""
    begin_request(db, write=write)
    if db.get_bind().dialect.name == "postgresql":
        read_only = "" if write else "SET TRANSACTION READ ONLY; "
        db.connection().exec_driver_sql(
            read_only + "SET LOCAL statement_timeout = '5s'; SET LOCAL lock_timeout = '2s'"
        )


def check_runtime_role(engine: Engine) -> None:
    """Optional startup guard for a dedicated public API deployment."""
    if engine.dialect.name != "postgresql":
        raise RuntimeError("独立 API 账号需要 PostgreSQL")
    with engine.connect() as db:
        permitted = db.exec_driver_sql("""
            SELECT current_user = 'naiwa_runtime'
               AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
               AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member = pg_roles.oid)
               AND NOT has_database_privilege(current_database(), 'CREATE')
               AND NOT has_schema_privilege('public', 'CREATE')
               AND NOT has_table_privilege('public.memes', 'INSERT, DELETE, TRUNCATE')
               AND NOT has_column_privilege('public.memes', 'name', 'UPDATE')
               AND NOT has_column_privilege('public.users', 'role', 'INSERT, UPDATE')
               AND NOT has_table_privilege('public.users', 'DELETE, TRUNCATE')
               AND has_table_privilege('public.memes', 'SELECT')
               AND has_column_privilege('public.memes', 'likes', 'UPDATE')
               AND has_column_privilege('public.users', 'username', 'INSERT')
               AND has_column_privilege('public.users', 'login_name', 'UPDATE')
               AND has_column_privilege('public.users', 'custom_avatar', 'UPDATE')
               AND has_table_privilege('public.sessions', 'INSERT')
               AND has_table_privilege('public.auth_throttles', 'SELECT')
               AND has_table_privilege('public.auth_throttles', 'INSERT')
               AND has_table_privilege('public.auth_throttles', 'DELETE')
               AND has_column_privilege('public.auth_throttles', 'attempts', 'UPDATE')
               AND has_column_privilege('public.auth_throttles', 'expires_at', 'UPDATE')
               AND has_table_privilege('public.user_likes', 'INSERT')
               AND has_column_privilege('public.users', 'bio', 'UPDATE')
               AND has_column_privilege('public.users', 'profile_public', 'UPDATE')
               AND has_column_privilege('public.users', 'likes_public', 'UPDATE')
               AND has_column_privilege('public.memes', 'contributor_id', 'UPDATE')
               AND has_column_privilege('public.meme_merges', 'snapshot', 'SELECT')
               AND has_column_privilege('public.restore_sources', 'sha256', 'SELECT')
               AND has_table_privilege('public.comments', 'INSERT')
               AND has_column_privilege('public.comment_votes', 'choice', 'UPDATE')
               AND has_column_privilege('public.notifications', 'read_at', 'UPDATE')
               AND has_table_privilege('public.submissions', 'INSERT')
               AND has_column_privilege('public.submissions', 'thumbnail', 'SELECT')
               AND NOT has_column_privilege('public.submissions', 'payload', 'SELECT')
               AND NOT has_column_privilege('public.submissions', 'status', 'UPDATE')
               AND NOT has_column_privilege('public.comments', 'status', 'UPDATE')
               AND has_sequence_privilege('public.comments_id_seq', 'USAGE')
               AND has_sequence_privilege('public.notifications_id_seq', 'USAGE')
               AND has_sequence_privilege('public.submissions_id_seq', 'USAGE')
            FROM pg_roles WHERE rolname = current_user
        """).scalar_one()
    if not permitted:
        raise RuntimeError("公开 API 数据库权限不符合 naiwa_runtime 配置，请检查独立角色与授权")
