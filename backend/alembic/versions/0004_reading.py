"""reading documents: page texts, analyses, extracted items

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-27 23:52:04.736408
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('document_texts',
    sa.Column('company_id', sa.Uuid(), nullable=False),
    sa.Column('stored_file_id', sa.Uuid(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('page_count', sa.Integer(), server_default='0', nullable=False),
    sa.Column('ocr_pages_total', sa.Integer(), server_default='0', nullable=False),
    sa.Column('ocr_pages_done', sa.Integer(), server_default='0', nullable=False),
    sa.Column('text_key', sa.Text(), nullable=True),
    sa.Column('message', sa.Text(), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ),
    sa.ForeignKeyConstraint(['stored_file_id'], ['stored_files.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'stored_file_id', name='uq_document_text_file')
    )
    op.create_index(op.f('ix_document_texts_company_id'), 'document_texts', ['company_id'], unique=False)
    op.create_table('tender_analyses',
    sa.Column('company_id', sa.Uuid(), nullable=False),
    sa.Column('tender_id', sa.Uuid(), nullable=False),
    sa.Column('status', sa.String(length=20), server_default='queued', nullable=False),
    sa.Column('step', sa.String(length=20), nullable=True),
    sa.Column('message', sa.Text(), nullable=True),
    sa.Column('trigger', sa.String(length=10), nullable=False),
    sa.Column('requested_by', sa.Uuid(), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ),
    sa.ForeignKeyConstraint(['requested_by'], ['users.id'], ),
    sa.ForeignKeyConstraint(['tender_id'], ['tenders.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_tender_analyses_company_id'), 'tender_analyses', ['company_id'], unique=False)
    op.create_index('ix_tender_analyses_tender_id', 'tender_analyses', ['tender_id'], unique=False)
    op.create_table('extracted_items',
    sa.Column('company_id', sa.Uuid(), nullable=False),
    sa.Column('tender_id', sa.Uuid(), nullable=False),
    sa.Column('analysis_id', sa.Uuid(), nullable=True),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('field_key', sa.String(length=30), nullable=True),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('origin_text', sa.Text(), nullable=True),
    sa.Column('value', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('doc_type', sa.String(length=100), nullable=True),
    sa.Column('years_required', sa.Integer(), nullable=True),
    sa.Column('tender_file_id', sa.Uuid(), nullable=True),
    sa.Column('page', sa.Integer(), nullable=True),
    sa.Column('snippet', sa.Text(), nullable=True),
    sa.Column('source', sa.String(length=10), nullable=False),
    sa.Column('needs_review', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('user_edited', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('removed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('superseded_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('checklist_choice', sa.String(length=20), server_default='auto', nullable=False),
    sa.Column('chosen_library_document_id', sa.Uuid(), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['analysis_id'], ['tender_analyses.id'], ),
    sa.ForeignKeyConstraint(['chosen_library_document_id'], ['library_documents.id'], ),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ),
    sa.ForeignKeyConstraint(['tender_file_id'], ['tender_files.id'], ),
    sa.ForeignKeyConstraint(['tender_id'], ['tenders.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_extracted_items_company_id'), 'extracted_items', ['company_id'], unique=False)
    op.create_index('ix_extracted_items_tender_id', 'extracted_items', ['tender_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_extracted_items_tender_id', table_name='extracted_items')
    op.drop_index(op.f('ix_extracted_items_company_id'), table_name='extracted_items')
    op.drop_table('extracted_items')
    op.drop_index('ix_tender_analyses_tender_id', table_name='tender_analyses')
    op.drop_index(op.f('ix_tender_analyses_company_id'), table_name='tender_analyses')
    op.drop_table('tender_analyses')
    op.drop_index(op.f('ix_document_texts_company_id'), table_name='document_texts')
    op.drop_table('document_texts')
