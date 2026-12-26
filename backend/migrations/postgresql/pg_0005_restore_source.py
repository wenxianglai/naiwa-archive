"""记录审核时采用修复图的原图摘要，防止原件再次入库。"""
import sqlalchemy as sa
from alembic import op

revision = "pg_0005"
down_revision = "pg_0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "restore_sources",
        sa.Column("sha256", sa.String(64), primary_key=True),
        sa.Column("meme_id", sa.BigInteger(), sa.ForeignKey("memes.id", ondelete="CASCADE"), nullable=False),
    )
    op.create_index("ix_restore_sources_meme_id", "restore_sources", ["meme_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT FROM restore_sources)")):
        raise RuntimeError("已有修复图，降级会丢失原图摘要。请先恢复完整备份。")
    op.drop_table("restore_sources")
