"""保留已有评论消息，新增投稿和发言的点赞通知，不补发历史点赞。"""
import sqlalchemy as sa
from alembic import op

revision = "pg_0016"
down_revision = "pg_0015"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column("notifications", "comment_id", nullable=True)
    for name, table in (("liker_id", "users"), ("liked_meme_id", "memes"), ("liked_comment_id", "comments")):
        op.add_column("notifications", sa.Column(name, sa.BigInteger(),
                                                 sa.ForeignKey(f"{table}.id", ondelete="CASCADE")))
    op.create_index("ix_notifications_liker_id", "notifications", ["liker_id"])
    op.create_unique_constraint("uq_notifications_meme_like", "notifications", ["liked_meme_id", "liker_id"])
    op.create_unique_constraint("uq_notifications_comment_like", "notifications", ["liked_comment_id", "liker_id"])
    op.create_check_constraint(
        "ck_notification_target", "notifications",
        "(comment_id IS NOT NULL AND liker_id IS NULL AND liked_meme_id IS NULL AND liked_comment_id IS NULL) OR "
        "(comment_id IS NULL AND liker_id IS NOT NULL AND liker_id <> user_id AND "
        "((liked_meme_id IS NULL) <> (liked_comment_id IS NULL)))",
    )


def downgrade():
    op.execute("DELETE FROM notifications WHERE liker_id IS NOT NULL")
    op.drop_constraint("ck_notification_target", "notifications", type_="check")
    op.drop_constraint("uq_notifications_meme_like", "notifications", type_="unique")
    op.drop_constraint("uq_notifications_comment_like", "notifications", type_="unique")
    op.drop_index("ix_notifications_liker_id", table_name="notifications")
    for name in ("liked_comment_id", "liked_meme_id", "liker_id"):
        op.drop_column("notifications", name)
    op.alter_column("notifications", "comment_id", nullable=False)
