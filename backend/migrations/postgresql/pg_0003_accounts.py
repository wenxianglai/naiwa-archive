"""Account sessions and likes. Leave legacy counters and anonymous rows intact."""
import sqlalchemy as sa
from alembic import op

revision = "pg_0003"
down_revision = "pg_0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
    op.create_index("ix_sessions_expires_at", "sessions", ["expires_at"])
    op.create_table(
        "user_likes",
        sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("meme_id", sa.BigInteger, sa.ForeignKey("memes.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_user_likes_meme_id", "user_likes", ["meme_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT FROM users) OR EXISTS (SELECT FROM user_likes)")):
        raise RuntimeError("已有账号数据，拒绝删除 Session 和点赞表。请使用完整备份恢复。")
    op.drop_table("user_likes")
    op.drop_table("sessions")
