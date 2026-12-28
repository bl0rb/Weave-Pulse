"""unattributed answers

Revision ID: 0004_unattributed_answers
Revises: 0003_answer_metadata
Create Date: 2026-12-28

"""
from typing import Sequence, Union

from alembic import op

revision: str = '0004_unattributed_answers'
down_revision: Union[str, None] = '0003_answer_metadata'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        INSERT INTO answer_collections (answer_ref, collection)
        SELECT id, '__none__' FROM answers
        WHERE NOT EXISTS (SELECT 1 FROM answer_collections WHERE answer_ref = answers.id)
    """)
    op.execute("""
        UPDATE answers SET collection_scope = '["__none__"]'
        WHERE EXISTS (SELECT 1 FROM answer_collections WHERE answer_ref = answers.id AND collection = '__none__')
        AND NOT EXISTS (SELECT 1 FROM answer_collections WHERE answer_ref = answers.id AND collection <> '__none__')
    """)


def downgrade() -> None:
    pass
