"""用户投稿独立暂存，审核结束释放图片内容。"""
import sqlalchemy as sa
from alembic import op

revision = "pg_0013"
down_revision = "pg_0012"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "submissions",
        sa.Column("id", sa.BigInteger(), sa.Identity(start=1), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("source_digest", sa.String(64), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("payload", sa.LargeBinary()),
        sa.Column("thumbnail", sa.LargeBinary()),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("meme_id", sa.BigInteger(), sa.ForeignKey("memes.id")),
        sa.Column("reason", sa.String(120)),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "(status = 'pending' AND payload IS NOT NULL AND reviewed_at IS NULL AND meme_id IS NULL) OR "
            "(status = 'accepted' AND payload IS NULL AND reviewed_at IS NOT NULL AND meme_id IS NOT NULL) OR "
            "(status = 'rejected' AND payload IS NULL AND reviewed_at IS NOT NULL AND meme_id IS NULL)",
            name="ck_submission_review",
        ),
    )
    op.create_index("ix_submissions_user_id", "submissions", ["user_id", "id"])
    op.create_index("ix_submissions_status", "submissions", ["status", "id"])


def downgrade():
    op.drop_table("submissions")
