"""Annexure workflow: directors and experience on the profile, list suggestions, annexures

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-12 16:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def _timestamps():
    return [
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    ]


def upgrade() -> None:
    op.add_column('company_profiles', sa.Column('directors', JSONB, server_default='[]', nullable=False))
    op.add_column('company_profiles', sa.Column('experience', JSONB, server_default='[]', nullable=False))

    op.create_table('profile_list_suggestions',
    sa.Column('company_id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('merge_key', sa.String(length=300), nullable=False),
    sa.Column('data', JSONB, server_default='{}', nullable=False),
    sa.Column('sources', JSONB, server_default='[]', nullable=False),
    sa.Column('status', sa.String(length=20), server_default='pending', nullable=False),
    *_timestamps(),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'kind', 'merge_key', name='uq_profile_list_suggestion'),
    )
    op.create_index(op.f('ix_profile_list_suggestions_company_id'), 'profile_list_suggestions', ['company_id'], unique=False)

    op.create_table('annexures',
    sa.Column('company_id', sa.Uuid(), nullable=False),
    sa.Column('tender_id', sa.Uuid(), nullable=True),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('extracted_item_id', sa.Uuid(), nullable=True),
    sa.Column('stored_file_id', sa.Uuid(), nullable=True),
    sa.Column('tender_file_id', sa.Uuid(), nullable=True),
    sa.Column('page_from', sa.Integer(), nullable=True),
    sa.Column('page_to', sa.Integer(), nullable=True),
    sa.Column('parent_id', sa.Uuid(), nullable=True),
    sa.Column('title', sa.Text(), nullable=False),
    sa.Column('items', JSONB, server_default='[]', nullable=False),
    sa.Column('orphaned_edits', JSONB, server_default='[]', nullable=False),
    sa.Column('steps', JSONB, server_default='{}', nullable=False),
    sa.Column('checks', JSONB, server_default='[]', nullable=False),
    sa.Column('reading_mode', sa.String(length=10), nullable=True),
    sa.Column('signatory', JSONB, server_default='{"kind": "profile"}', nullable=False),
    sa.Column('bid_document_id', sa.Uuid(), nullable=True),
    sa.Column('created_by', sa.Uuid(), nullable=True),
    sa.Column('removed_at', sa.DateTime(timezone=True), nullable=True),
    *_timestamps(),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ),
    sa.ForeignKeyConstraint(['tender_id'], ['tenders.id'], ),
    sa.ForeignKeyConstraint(['extracted_item_id'], ['extracted_items.id'], ),
    sa.ForeignKeyConstraint(['stored_file_id'], ['stored_files.id'], ),
    sa.ForeignKeyConstraint(['tender_file_id'], ['tender_files.id'], ),
    sa.ForeignKeyConstraint(['parent_id'], ['annexures.id'], ),
    sa.ForeignKeyConstraint(['bid_document_id'], ['bid_documents.id'], ),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_annexures_company_id'), 'annexures', ['company_id'], unique=False)
    op.create_index('ix_annexures_tender_id', 'annexures', ['tender_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_annexures_tender_id', table_name='annexures')
    op.drop_index(op.f('ix_annexures_company_id'), table_name='annexures')
    op.drop_table('annexures')
    op.drop_index(op.f('ix_profile_list_suggestions_company_id'), table_name='profile_list_suggestions')
    op.drop_table('profile_list_suggestions')
    op.drop_column('company_profiles', 'experience')
    op.drop_column('company_profiles', 'directors')
