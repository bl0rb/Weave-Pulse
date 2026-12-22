"""answer metadata

Revision ID: 0003_answer_metadata
Revises: 0002_feedback_history_purpose
Create Date: 2026-12-22

"""
import json
import uuid
from collections import defaultdict
from typing import Any, Sequence, Union

import sqlalchemy as sa

from alembic import context, op

revision: str = '0003_answer_metadata'
down_revision: Union[str, None] = '0002_feedback_history_purpose'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

KEY_LENGTH = 500
BATCH_SIZE = 50

answers = sa.table('answers', sa.column('id', sa.Uuid(as_uuid=True)))
answer_sources = sa.table(
    'answer_sources', sa.column('answer_ref', sa.Uuid(as_uuid=True)), sa.column('metadata', sa.JSON())
)
answer_metadata = sa.table(
    'answer_metadata',
    sa.column('answer_ref', sa.Uuid(as_uuid=True)),
    sa.column('key', sa.String()),
    sa.column('value', sa.Text()),
)


def _texts(value: Any) -> list[str]:
    items = value if isinstance(value, list) else [value]
    return [item if isinstance(item, str) else json.dumps(item) for item in items]


def _backfill(connection: sa.Connection) -> None:
    last: uuid.UUID | None = None
    while True:
        page = sa.select(answers.c.id).order_by(answers.c.id).limit(BATCH_SIZE)
        if last is not None:
            page = page.where(answers.c.id > last)
        ids = list(connection.scalars(page))
        if not ids:
            return
        entries: dict[tuple[uuid.UUID, str], set[str]] = defaultdict(set)
        for answer_ref, metadata in connection.execute(
            sa.select(answer_sources.c.answer_ref, answer_sources.c.metadata).where(
                answer_sources.c.answer_ref.in_(ids)
            )
        ):
            for key, value in (metadata or {}).items():
                if len(key) <= KEY_LENGTH:
                    entries[answer_ref, key].update(_texts(value))
        rows = [
            {'answer_ref': answer_ref, 'key': key, 'value': value}
            for (answer_ref, key), values in entries.items()
            for value in sorted(values) or [None]
        ]
        if rows:
            connection.execute(sa.insert(answer_metadata), rows)
        last = ids[-1]


def upgrade() -> None:
    if context.is_offline_mode():
        raise RuntimeError('0003_answer_metadata backfills existing rows and needs a live database connection')
    op.create_table(
        'answer_metadata',
        sa.Column(
            'id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), primary_key=True, autoincrement=True
        ),
        sa.Column(
            'answer_ref',
            sa.Uuid(as_uuid=True),
            sa.ForeignKey('answers.id', ondelete='CASCADE'),
            nullable=False,
        ),
        sa.Column('key', sa.String(KEY_LENGTH), nullable=False),
        sa.Column('value', sa.Text(), nullable=True),
    )
    _backfill(op.get_bind())
    op.create_index('ix_answer_metadata_answer_key', 'answer_metadata', ['answer_ref', 'key'])


def downgrade() -> None:
    op.drop_index('ix_answer_metadata_answer_key', table_name='answer_metadata')
    op.drop_table('answer_metadata')
