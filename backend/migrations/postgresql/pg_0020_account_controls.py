"""账号功能限制、封禁及投稿动态可见性。"""
import sqlalchemy as sa
from alembic import op

revision = "pg_0020"
down_revision = "pg_0019"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("restrictions", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("submissions", sa.Column("activity_hidden", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    if op.get_bind().scalar(sa.text(
        "SELECT EXISTS (SELECT 1 FROM users WHERE restrictions::jsonb <> '[]'::jsonb) "
        "OR EXISTS (SELECT 1 FROM submissions WHERE activity_hidden)"
    )):
        raise RuntimeError("仍有账号限制或已隐藏的投稿动态，不能降级")
    op.drop_column("submissions", "activity_hidden")
    op.drop_column("users", "restrictions")
