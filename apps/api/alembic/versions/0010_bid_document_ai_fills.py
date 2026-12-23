"""Bid documents: the blanks Claude filled, with their sources, for a person to review

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-23 12:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('bid_documents', sa.Column('ai_fills', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False))


def downgrade() -> None:
    op.drop_column('bid_documents', 'ai_fills')
