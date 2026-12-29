"""eval result case index

Revision ID: 0006_eval_result_case_index
Revises: 0005_eval_reports
Create Date: 2026-12-29

"""
from typing import Sequence, Union

from alembic import op

revision: str = '0006_eval_result_case_index'
down_revision: Union[str, None] = '0005_eval_reports'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index('ix_eval_results_case_id', 'eval_results', ['case_id'])


def downgrade() -> None:
    op.drop_index('ix_eval_results_case_id', table_name='eval_results')
