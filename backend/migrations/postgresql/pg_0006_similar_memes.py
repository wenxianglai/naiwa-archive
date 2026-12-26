"""保存相关奶蛙的画面相似度排名。"""
import sqlalchemy as sa
from alembic import op

revision = "pg_0006"
down_revision = "pg_0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "similar_memes",
        sa.Column("meme_id", sa.BigInteger(), sa.ForeignKey("memes.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("similar_id", sa.BigInteger(), sa.ForeignKey("memes.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("position", sa.Integer(), nullable=False),
    )
    op.create_index("ix_similar_memes_similar_id", "similar_memes", ["similar_id"])


def downgrade():
    op.drop_table("similar_memes")
