"""Reversible merges, private vote provenance and media ownership."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "pg_0008"
down_revision = "pg_0007"
branch_labels = None
depends_on = None


def upgrade():
    # 本地旧版 pg_0007 只建了限流表，先补齐同版本号的查重表。
    bind = op.get_bind()
    schema = bind.scalar(sa.text("SELECT current_schema()"))
    inspector = sa.inspect(bind)
    if (inspector.has_table("auth_throttles", schema=schema)
            and not inspector.has_table("duplicate_candidates", schema=schema)):
        from migrations.postgresql.pg_0007_duplicate_review import upgrade as create_duplicate_review
        create_duplicate_review()

    op.execute("LOCK TABLE memes, user_likes IN SHARE ROW EXCLUSIVE MODE")
    op.add_column("memes", sa.Column("legacy_likes", sa.Integer(), server_default="0", nullable=False))
    op.add_column("memes", sa.Column("merged_into_id", sa.BigInteger(), sa.ForeignKey("memes.id")))
    op.add_column("memes", sa.Column("media_owner_id", sa.BigInteger(), sa.ForeignKey("memes.id")))
    op.create_index("ix_memes_merged_into_id", "memes", ["merged_into_id"])
    op.execute("UPDATE memes SET legacy_likes = likes - (SELECT count(*) FROM user_likes WHERE meme_id = memes.id)")
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT FROM memes WHERE legacy_likes < 0)")):
        raise RuntimeError("账号点赞数超过图片总数，请先核对点赞记录")
    op.create_check_constraint("ck_legacy_likes", "memes", "legacy_likes >= 0 AND legacy_likes <= likes")
    op.create_check_constraint("ck_alias", "memes", "merged_into_id IS NULL OR (merged_into_id <> id AND deleted_at IS NULL)")
    op.create_table(
        "meme_merges",
        sa.Column("id", sa.BigInteger(), sa.Identity(start=1), primary_key=True),
        sa.Column("target_id", sa.BigInteger(), sa.ForeignKey("memes.id"), nullable=False),
        sa.Column("source_id", sa.BigInteger(), sa.ForeignKey("memes.id"), nullable=False),
        sa.Column("candidate_id", sa.BigInteger(), sa.ForeignKey("duplicate_candidates.id", ondelete="SET NULL")),
        sa.Column("operation_id", sa.String(80), nullable=False, unique=True),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("snapshot", JSONB(), nullable=False),
        sa.Column("undo_operation_id", sa.String(80), unique=True),
        sa.Column("undo_hash", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("undone_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("source_id <> target_id", name="ck_merge_distinct"),
    )
    op.create_index("ix_meme_merges_source_id", "meme_merges", ["source_id"])
    op.create_index("ix_merge_stack", "meme_merges", ["target_id", "undone_at", "id"])
    op.create_table(
        "meme_merge_likes",
        sa.Column("merge_id", sa.BigInteger(), sa.ForeignKey("meme_merges.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("target_at", sa.DateTime(timezone=True)),
        sa.Column("source_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_meme_merge_likes_user_id", "meme_merge_likes", ["user_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT FROM meme_merges)")):
        raise RuntimeError("存在合并历史，降级会丢失记录。请使用升级前备份。")
    op.drop_table("meme_merge_likes")
    op.drop_table("meme_merges")
    op.drop_constraint("ck_alias", "memes", type_="check")
    op.drop_constraint("ck_legacy_likes", "memes", type_="check")
    for column in ("media_owner_id", "merged_into_id", "legacy_likes"):
        op.drop_column("memes", column)
