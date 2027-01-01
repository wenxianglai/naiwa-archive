"""审核通过时创建站内消息，不补发历史评论。"""
import sqlalchemy as sa
from alembic import op

revision = "pg_0015"
down_revision = "pg_0014"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "notifications",
        sa.Column("id", sa.BigInteger(), sa.Identity(start=1), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("comment_id", sa.BigInteger(), sa.ForeignKey("comments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("comment_id", name="uq_notifications_comment"),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id", "id"])


def downgrade():
    op.drop_table("notifications")
