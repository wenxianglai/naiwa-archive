"""公开排行按点赞数和编号翻页。"""
import sqlalchemy as sa
from alembic import op

revision = "pg_0019"
down_revision = "pg_0018"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_memes_visible_rank", "memes", ["likes", "id"],
                    postgresql_where=sa.text("deleted_at IS NULL AND merged_into_id IS NULL"))


def downgrade():
    op.drop_index("ix_memes_visible_rank", table_name="memes")
