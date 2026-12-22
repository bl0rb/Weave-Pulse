"""feedback history purpose

Revision ID: 0002_feedback_history_purpose
Revises: 0001_init
Create Date: 2026-12-22

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = '0002_feedback_history_purpose'
down_revision: Union[str, None] = '0001_init'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('feedback_history') as batch:
        batch.add_column(sa.Column('purpose', sa.String(16), nullable=False, server_default='production'))


def downgrade() -> None:
    with op.batch_alter_table('feedback_history') as batch:
        batch.drop_column('purpose')
