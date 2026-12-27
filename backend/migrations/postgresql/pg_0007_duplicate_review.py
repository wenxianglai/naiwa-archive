"""Persist duplicate review decisions independently of website recommendations."""
import sqlalchemy as sa
from alembic import op

revision = "pg_0007"
down_revision = "pg_0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "duplicate_candidates",
        sa.Column("id", sa.BigInteger(), sa.Identity(start=1), primary_key=True),
        sa.Column("a_id", sa.BigInteger(), sa.ForeignKey("memes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("b_id", sa.BigInteger(), sa.ForeignKey("memes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("a_digest", sa.String(64), nullable=False),
        sa.Column("b_digest", sa.String(64), nullable=False),
        sa.Column("model_version", sa.String(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("revision", sa.String(32), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("a_id", "b_id", "a_digest", "b_digest", name="uq_duplicate_images"),
        sa.CheckConstraint("a_id < b_id", name="ck_duplicate_order"),
        sa.CheckConstraint("score >= 0 AND score <= 1", name="ck_duplicate_score"),
        sa.CheckConstraint("status IN ('pending','dismissed','deferred','confirmed')", name="ck_duplicate_status"),
    )
    op.create_index("ix_duplicate_review", "duplicate_candidates", ["active", "status", "score", "id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT FROM duplicate_candidates)")):
        raise RuntimeError("查重记录仍在使用，降级会丢失复核决定。请从升级前备份恢复。")
    op.drop_table("duplicate_candidates")
