"""图片评论、回复和账号投票，已有图库不生成示例内容。"""
import sqlalchemy as sa
from alembic import op

revision = "pg_0014"
down_revision = "pg_0013"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "comments",
        sa.Column("id", sa.BigInteger(), sa.Identity(start=1), primary_key=True),
        sa.Column("meme_id", sa.BigInteger(), sa.ForeignKey("memes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("root_id", sa.BigInteger(), sa.ForeignKey("comments.id", ondelete="CASCADE")),
        sa.Column("reply_to_id", sa.BigInteger(), sa.ForeignKey("comments.id", ondelete="SET NULL")),
        sa.Column("text", sa.String(300), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_comment_status"),
    )
    op.create_index("ix_comments_picture", "comments", ["meme_id", "root_id", "id"])
    op.create_index("ix_comments_review", "comments", ["status", "id"])
    for key in ("user_id", "root_id", "reply_to_id"):
        op.create_index(f"ix_comments_{key}", "comments", [key])
    op.create_table(
        "comment_votes",
        sa.Column("comment_id", sa.BigInteger(), sa.ForeignKey("comments.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("choice", sa.String(4), nullable=False),
        sa.CheckConstraint("choice IN ('up', 'down')", name="ck_comment_vote"),
    )
    op.create_index("ix_comment_votes_user_id", "comment_votes", ["user_id"])


def downgrade():
    op.drop_table("comment_votes")
    op.drop_table("comments")
