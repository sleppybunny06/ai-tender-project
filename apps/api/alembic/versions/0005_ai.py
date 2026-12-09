"""AI results on tenders: reading summary, bid assessment, relevance

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-09 12:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('tenders', sa.Column('ai', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False))


def downgrade() -> None:
    op.drop_column('tenders', 'ai')
