"""archive and account schema

Revision ID: pg_0001
Revises:
Create Date: 2026-12-23 19:24:26.935292

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'pg_0001'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('avatars',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=40), nullable=False),
        sa.Column('filename', sa.String(), nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('sort_order', sa.Integer(), server_default='0', nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('filename')
    )
    op.create_table('series',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=40), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name')
    )
    op.create_table('tags',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=40), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name')
    )
    op.create_table('visitors',
        sa.Column('visitor_hash', sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint('visitor_hash')
    )
    op.create_table('memes',
        sa.Column('id', sa.BigInteger(), sa.Identity(always=False, start=1), nullable=False),
        sa.Column('series_id', sa.Integer(), nullable=True),
        sa.Column('likes', sa.Integer(), server_default='0', nullable=False),
        sa.Column('sha256', sa.String(length=64), nullable=False),
        sa.Column('extension', sa.String(length=3), nullable=False),
        sa.Column('width', sa.Integer(), nullable=False),
        sa.Column('height', sa.Integer(), nullable=False),
        sa.Column('file_size', sa.BigInteger(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("extension IN ('jpg', 'png')", name='ck_extension'),
        sa.CheckConstraint('likes >= 0', name='ck_likes'),
        sa.CheckConstraint('width > 0 AND height > 0 AND file_size > 0', name='ck_dimensions'),
        sa.ForeignKeyConstraint(['series_id'], ['series.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('sha256'),
    )
    op.create_index(op.f('ix_memes_series_id'), 'memes', ['series_id'], unique=False)
    op.create_table('users',
        sa.Column('id', sa.BigInteger(), sa.Identity(always=False, start=1), nullable=False),
        sa.Column('username', sa.String(length=20), nullable=False),
        sa.Column('avatar_id', sa.Integer(), nullable=True),
        sa.Column('password_hash', sa.String(), nullable=False),
        sa.Column('recovery_code_hash', sa.String(), nullable=True),
        sa.Column('role', sa.String(length=20), server_default='user', nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('last_login_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['avatar_id'], ['avatars.id'], ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table('meme_tags',
        sa.Column('meme_id', sa.BigInteger(), nullable=False),
        sa.Column('tag_id', sa.Integer(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['meme_id'], ['memes.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['tag_id'], ['tags.id'], ),
        sa.PrimaryKeyConstraint('meme_id', 'tag_id')
    )
    op.create_index(op.f('ix_meme_tags_tag_id'), 'meme_tags', ['tag_id'], unique=False)
    op.create_table('visitor_likes',
        sa.Column('visitor_hash', sa.String(length=64), nullable=False),
        sa.Column('meme_id', sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(['meme_id'], ['memes.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['visitor_hash'], ['visitors.visitor_hash'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('visitor_hash', 'meme_id')
    )
    op.create_index(op.f('ix_visitor_likes_meme_id'), 'visitor_likes', ['meme_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_visitor_likes_meme_id'), table_name='visitor_likes')
    op.drop_table('visitor_likes')
    op.drop_index(op.f('ix_meme_tags_tag_id'), table_name='meme_tags')
    op.drop_table('meme_tags')
    op.drop_table('users')
    op.drop_index(op.f('ix_memes_series_id'), table_name='memes')
    op.drop_table('memes')
    op.drop_table('visitors')
    op.drop_table('tags')
    op.drop_table('series')
    op.drop_table('avatars')
