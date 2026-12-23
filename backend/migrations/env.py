"""Run migrations against the same archive root as the import CLI."""
from pathlib import Path

from alembic import context

from app.database import database, storage_root
from app.models import Base

root = Path(context.config.attributes.get("storage_root") or storage_root())
root.mkdir(parents=True, exist_ok=True)
engine = database(root)
try:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()
finally:
    engine.dispose()
