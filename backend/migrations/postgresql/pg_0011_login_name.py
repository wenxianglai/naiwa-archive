"""登录用户名与可重名的昵称分开，旧账号可在验证密码后自选。"""
import sqlalchemy as sa
from alembic import op

revision = "pg_0011"
down_revision = "pg_0010"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("login_name", sa.String(20), nullable=True))
    op.create_unique_constraint("uq_users_login_name", "users", ["login_name"])


def downgrade():
    op.drop_constraint("uq_users_login_name", "users", type_="unique")
    op.drop_column("users", "login_name")
