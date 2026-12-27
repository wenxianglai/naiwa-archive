"""Report which database and files the API, Admin and CLI are using. No credentials."""
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.database import check_schema, database, storage_root


def main():
    engine = database()
    try:
        print(f"PostgreSQL  {engine.url.host}:{engine.url.port} / {engine.url.database}")
        print(f"Media       {storage_root()}")
        check_schema(engine)
        with engine.connect() as conn:
            row = conn.execute(text("""
                SELECT current_user, current_database(), current_schema(),
                       current_setting('server_version'), version_num,
                       (SELECT count(*) FROM memes WHERE deleted_at IS NULL AND merged_into_id IS NULL)
                FROM alembic_version
            """)).one()
            print(f"Connected   {row[0]} @ {row[1]}.{row[2]} (PostgreSQL {row[3]})")
            print(f"Revision    {row[4]}\nMemes       {row[5]}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, SQLAlchemyError) as exc:
        raise SystemExit(f"检查未通过：{exc}") from exc
