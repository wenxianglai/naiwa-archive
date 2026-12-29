"""保存用户上传的自定义头像版本。"""
import sqlalchemy as sa
from alembic import op

revision = "pg_0010"
down_revision = "pg_0009"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("custom_avatar", sa.String(64), nullable=True))


def downgrade():
    op.drop_column("users", "custom_avatar")
