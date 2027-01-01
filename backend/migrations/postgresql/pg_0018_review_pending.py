"""将重新审核的图片与普通下架分开，复用原有的可见性条件。"""
import sqlalchemy as sa
from alembic import op

revision = "pg_0018"
down_revision = "pg_0017"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("memes", sa.Column("review_pending", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_check_constraint("ck_review_hidden", "memes", "NOT review_pending OR deleted_at IS NOT NULL")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM memes WHERE review_pending)")):
        raise RuntimeError("仍有图片待复审，不能移除复审状态")
    op.drop_constraint("ck_review_hidden", "memes", type_="check")
    op.drop_column("memes", "review_pending")
