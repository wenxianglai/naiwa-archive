"""GIF archive media. Static rows keep their original IDs, hashes, paths and version."""
from alembic import op
import sqlalchemy as sa

revision = "pg_0020"
down_revision = "pg_0019"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("memes", sa.Column("frame_count", sa.Integer(), server_default="1", nullable=False))
    op.add_column("memes", sa.Column("duration_ms", sa.Integer()))
    op.drop_constraint("ck_extension", "memes", type_="check")
    op.create_check_constraint("ck_extension", "memes", "extension IN ('jpg', 'png', 'gif')")
    op.create_check_constraint("ck_media_frames", "memes", """
        (extension <> 'gif' AND frame_count = 1 AND duration_ms IS NULL)
        OR (extension = 'gif' AND frame_count BETWEEN 1 AND 300
            AND duration_ms IS NOT NULL AND duration_ms BETWEEN 0 AND 30000
            AND file_size <= 10485760 AND width <= 1920 AND height <= 1920
            AND CAST(width AS BIGINT) * height <= 100000000 / NULLIF(frame_count, 0))
    """)


def downgrade():
    # An alias, hidden row or merge snapshot may be the only remaining reference.
    connection = op.get_bind()
    connection.execute(sa.text("LOCK TABLE memes, meme_merges IN ACCESS EXCLUSIVE MODE"))
    if connection.scalar(sa.text("""
        SELECT EXISTS (SELECT FROM memes WHERE extension = 'gif')
            OR EXISTS (SELECT FROM meme_merges WHERE snapshot @? '$.*.media.extension ? (@ == "gif")')
    """)):
        raise RuntimeError("图库或合并历史仍有 GIF，不能降级。请停止导入并使用兼容 GIF 的代码恢复服务。")
    op.drop_constraint("ck_media_frames", "memes", type_="check")
    op.drop_constraint("ck_extension", "memes", type_="check")
    op.create_check_constraint("ck_extension", "memes", "extension IN ('jpg', 'png')")
    op.drop_column("memes", "duration_ms")
    op.drop_column("memes", "frame_count")
