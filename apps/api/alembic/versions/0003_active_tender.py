"""active tender for the Chrome extension

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-27 15:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('active_tender_id', sa.Uuid(), nullable=True))
    op.add_column('users', sa.Column('active_tender_expires_at', sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        'fk_users_active_tender_id', 'users', 'tenders', ['active_tender_id'], ['id'], ondelete='SET NULL'
    )


def downgrade() -> None:
    op.drop_constraint('fk_users_active_tender_id', 'users', type_='foreignkey')
    op.drop_column('users', 'active_tender_expires_at')
    op.drop_column('users', 'active_tender_id')
