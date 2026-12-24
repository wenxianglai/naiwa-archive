"""PostgreSQL only. The old SQLite revisions remain archived under versions/."""
from alembic import context

from app.database import database
from app.models import Base


def migrate(connection):
    if connection.dialect.name != "postgresql":
        raise RuntimeError("This migration requires PostgreSQL.")
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        # The two VS Code tasks can start migrations at the same time.
        connection.exec_driver_sql("SELECT pg_advisory_xact_lock(3018750)")
        context.run_migrations()


external = context.config.attributes.get("connection")
if external is not None:
    migrate(external)
else:
    engine = database()
    try:
        with engine.connect() as conn:
            migrate(conn)
    finally:
        engine.dispose()
