"""Reading the company's own documents: details found in each, and which document filled each profile field

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-10 12:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('library_documents', sa.Column('read_status', sa.String(length=20), nullable=True))
    op.add_column('library_documents', sa.Column('read_message', sa.Text(), nullable=True))
    op.add_column('library_documents', sa.Column('facts', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False))
    op.add_column('company_profiles', sa.Column('filled_from', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False))


def downgrade() -> None:
    op.drop_column('company_profiles', 'filled_from')
    op.drop_column('library_documents', 'facts')
    op.drop_column('library_documents', 'read_message')
    op.drop_column('library_documents', 'read_status')
