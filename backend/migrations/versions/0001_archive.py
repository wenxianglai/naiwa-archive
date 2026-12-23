"""Initial archive. IDs are not recycled when the highest record is deleted."""
from alembic import op
import sqlalchemy as sa

revision = "0001_archive"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tag", sa.JSON(), nullable=False),
        sa.Column("series", sa.String(40), nullable=True),
        sa.Column("likes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sha256", sa.String(64), unique=True, nullable=False),
        sa.Column("extension", sa.String(3), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.CheckConstraint("likes >= 0", name="ck_likes"),
        sa.CheckConstraint("width > 0 AND height > 0", name="ck_dimensions"),
        sa.CheckConstraint("extension IN ('jpg', 'png')", name="ck_extension"),
        sqlite_autoincrement=True,
    )


def downgrade() -> None:
    op.drop_table("memes")
