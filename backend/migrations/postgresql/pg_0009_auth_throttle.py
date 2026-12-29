"""保存跨进程共享的账号限流计数。"""
import sqlalchemy as sa
from alembic import op

revision = "pg_0009"
down_revision = "pg_0008"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    schema = bind.scalar(sa.text("SELECT current_schema()"))
    if sa.inspect(bind).has_table("auth_throttles", schema=schema):
        return
    op.create_table(
        "auth_throttles",
        sa.Column("bucket_hash", sa.String(64), primary_key=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_auth_throttles_expires_at", "auth_throttles", ["expires_at"])


def downgrade():
    op.drop_table("auth_throttles")
