"""审核结果只发给作者。历史发言和投稿不补发。"""
import sqlalchemy as sa
from alembic import op

revision = "pg_0017"
down_revision = "pg_0016"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("comments", sa.Column("reason", sa.String(120)))
    for target in ("comment", "submission"):
        column = f"review_{target}_id"
        op.add_column("notifications", sa.Column(column, sa.BigInteger(),
                                                sa.ForeignKey(f"{target}s.id", ondelete="CASCADE")))
        op.create_unique_constraint(f"uq_notifications_review_{target}", "notifications", [column])
    op.drop_constraint("ck_notification_target", "notifications", type_="check")
    op.create_check_constraint(
        "ck_notification_target", "notifications",
        "num_nonnulls(comment_id, review_comment_id, review_submission_id, liked_meme_id, liked_comment_id) = 1 AND "
        "((liker_id IS NOT NULL) = (liked_meme_id IS NOT NULL OR liked_comment_id IS NOT NULL)) AND "
        "(liker_id IS NULL OR liker_id <> user_id)",
    )


def downgrade():
    op.execute("DELETE FROM notifications WHERE review_comment_id IS NOT NULL OR review_submission_id IS NOT NULL")
    op.drop_constraint("ck_notification_target", "notifications", type_="check")
    for target in ("comment", "submission"):
        op.drop_constraint(f"uq_notifications_review_{target}", "notifications", type_="unique")
        op.drop_column("notifications", f"review_{target}_id")
    op.create_check_constraint(
        "ck_notification_target", "notifications",
        "(comment_id IS NOT NULL AND liker_id IS NULL AND liked_meme_id IS NULL AND liked_comment_id IS NULL) OR "
        "(comment_id IS NULL AND liker_id IS NOT NULL AND liker_id <> user_id AND "
        "((liked_meme_id IS NULL) <> (liked_comment_id IS NULL)))",
    )
    op.drop_column("comments", "reason")
