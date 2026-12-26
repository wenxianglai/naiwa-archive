"""Optional curator-supplied image name. Existing rows remain unnamed."""
import sqlalchemy as sa
from alembic import op

revision = "pg_0004"
down_revision = "pg_0003"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("memes", sa.Column("name", sa.String(40), nullable=True))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT FROM memes WHERE name IS NOT NULL)")):
        raise RuntimeError("已有图片名称，降级将丢失数据。请先恢复完整备份。")
    op.drop_column("memes", "name")
