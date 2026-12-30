"""已有用户默认不公开，存量图片不推断投稿人。"""
import sqlalchemy as sa
from alembic import op

revision = "pg_0012"
down_revision = "pg_0011"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("bio", sa.String(80), nullable=False, server_default=""))
    for field in ("profile_public", "likes_public"):
        op.add_column("users", sa.Column(field, sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("memes", sa.Column("contributor_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key("fk_memes_contributor", "memes", "users", ["contributor_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_memes_contributor_id", "memes", ["contributor_id"])


def downgrade():
    op.drop_index("ix_memes_contributor_id", table_name="memes")
    op.drop_constraint("fk_memes_contributor", "memes", type_="foreignkey")
    op.drop_column("memes", "contributor_id")
    for field in ("likes_public", "profile_public", "bio"):
        op.drop_column("users", field)
