"""Publish replacement files without changing the previous version in place."""
import sqlalchemy as sa
from alembic import op

revision = "pg_0002"
down_revision = "pg_0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("memes", sa.Column("media_version", sa.String(32), nullable=True))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM memes WHERE media_version IS NOT NULL")):
        raise RuntimeError("存在新版媒体路径，降级前请恢复完整的旧备份。")
    op.drop_column("memes", "media_version")
