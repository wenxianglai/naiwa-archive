"""Keep existing meme IDs and counters. Only add anonymous like relationships."""
from alembic import op
import sqlalchemy as sa

revision = "0002_visitor_likes"
down_revision = "0001_archive"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "visitors",
        sa.Column("visitor_hash", sa.String(64), primary_key=True),
    )
    op.create_table(
        "visitor_likes",
        sa.Column("visitor_hash", sa.String(64), sa.ForeignKey("visitors.visitor_hash", ondelete="CASCADE"), primary_key=True),
        sa.Column("meme_id", sa.Integer(), sa.ForeignKey("memes.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_index("ix_visitor_likes_meme_id", "visitor_likes", ["meme_id"])


def downgrade() -> None:
    op.drop_table("visitor_likes")
    op.drop_table("visitors")
