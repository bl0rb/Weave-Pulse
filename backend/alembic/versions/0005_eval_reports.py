"""eval reports

Revision ID: 0005_eval_reports
Revises: 0004_unattributed_answers
Create Date: 2026-12-28

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = '0005_eval_reports'
down_revision: Union[str, None] = '0004_unattributed_answers'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'eval_reports',
        sa.Column('id', sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            'run_id', sa.Uuid(as_uuid=True), sa.ForeignKey('eval_runs.id', ondelete='CASCADE'), nullable=False
        ),
        sa.Column('token_sha256', sa.String(64), nullable=False, unique=True),
        sa.Column('created_by_token_id', sa.Uuid(as_uuid=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_eval_reports_run_id', 'eval_reports', ['run_id'])
    op.create_index('ix_eval_reports_expires_at', 'eval_reports', ['expires_at'])


def downgrade() -> None:
    op.drop_index('ix_eval_reports_expires_at', table_name='eval_reports')
    op.drop_index('ix_eval_reports_run_id', table_name='eval_reports')
    op.drop_table('eval_reports')
