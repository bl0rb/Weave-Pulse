"""init

Revision ID: 0001_init
Revises:
Create Date: 2026-12-22

"""
from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = '0001_init'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), 'postgresql')
ID = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')
OPAQUE = sa.String(200)
TS = sa.DateTime(timezone=True)


def _tenant_columns() -> list[sa.Column]:
    return [
        sa.Column('tenant_id', OPAQUE, nullable=False),
        sa.Column('installation_id', OPAQUE, nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        'api_tokens',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('token_sha256', sa.String(64), nullable=False),
        sa.Column('label', sa.String(100), nullable=False),
        sa.Column('tenant_id', OPAQUE, nullable=False),
        sa.Column('installation_id', OPAQUE, nullable=True),
        sa.Column('scopes', JSON, nullable=False),
        sa.Column('allowed_collections', JSON, nullable=False),
        sa.Column('created_at', TS, nullable=False),
        sa.Column('expires_at', TS, nullable=True),
        sa.Column('revoked_at', TS, nullable=True),
        sa.Column('last_used_at', TS, nullable=True),
        sa.UniqueConstraint('token_sha256'),
    )
    op.create_index('ix_api_tokens_tenant_id', 'api_tokens', ['tenant_id'])

    op.create_table(
        'event_inbox',
        sa.Column('id', ID, primary_key=True, autoincrement=True),
        *_tenant_columns(),
        sa.Column('event_id', sa.Uuid(), nullable=False),
        sa.Column('answer_id', sa.Uuid(), nullable=False),
        sa.Column('event_name', sa.String(64), nullable=False),
        sa.Column('schema_version', sa.String(16), nullable=False),
        sa.Column('occurred_at', TS, nullable=False),
        sa.Column('received_at', TS, nullable=False),
        sa.Column('transport', sa.String(16), nullable=False),
        sa.Column('content_hash', sa.String(64), nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('payload', JSON, nullable=True),
        sa.Column('content_encrypted', sa.Text(), nullable=True),
        sa.Column('processed_at', TS, nullable=True),
        sa.UniqueConstraint('tenant_id', 'installation_id', 'event_id', name='uq_event_inbox_event'),
    )
    op.create_index('ix_event_inbox_answer', 'event_inbox', ['tenant_id', 'installation_id', 'answer_id'])
    op.create_index(
        'ix_event_inbox_content_received',
        'event_inbox',
        ['received_at'],
        postgresql_where=sa.text('content_encrypted IS NOT NULL'),
        sqlite_where=sa.text('content_encrypted IS NOT NULL'),
    )

    op.create_table(
        'processing_jobs',
        sa.Column('id', ID, primary_key=True, autoincrement=True),
        sa.Column('inbox_id', ID, sa.ForeignKey('event_inbox.id', ondelete='CASCADE'), nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('available_at', TS, nullable=False),
        sa.Column('last_error', sa.String(500), nullable=True),
        sa.Column('created_at', TS, nullable=False),
        sa.Column('finished_at', TS, nullable=True),
        sa.UniqueConstraint('inbox_id'),
    )
    op.create_index('ix_processing_jobs_due', 'processing_jobs', ['status', 'available_at'])

    op.create_table(
        'answers',
        sa.Column('id', sa.Uuid(), primary_key=True),
        *_tenant_columns(),
        sa.Column('answer_id', sa.Uuid(), nullable=False),
        sa.Column('terminal_event_id', sa.Uuid(), nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('occurred_at', TS, nullable=False),
        sa.Column('received_at', TS, nullable=False),
        sa.Column('schema_version', sa.String(16), nullable=False),
        sa.Column('purpose', sa.String(16), nullable=False),
        sa.Column('profile', sa.String(16), nullable=False),
        sa.Column('run_id', OPAQUE, nullable=True),
        sa.Column('query_id', OPAQUE, nullable=True),
        sa.Column('is_benchmark', sa.Boolean(), nullable=False),
        sa.Column('trace_id', sa.String(32), nullable=True),
        sa.Column('collection_scope', JSON, nullable=False),
        sa.Column('channel', sa.String(32), nullable=False),
        sa.Column('bot_id', OPAQUE, nullable=False),
        sa.Column('bot_version', sa.String(500), nullable=True),
        sa.Column('model', sa.String(500), nullable=True),
        sa.Column('index_version', sa.String(500), nullable=True),
        sa.Column('outcome', sa.String(16), nullable=True),
        sa.Column('guard_reason', sa.String(500), nullable=True),
        sa.Column('error_code', sa.String(32), nullable=True),
        sa.Column('stage', sa.String(16), nullable=True),
        sa.Column('duration_ms', sa.BigInteger(), nullable=True),
        sa.Column('ttft_ms', sa.BigInteger(), nullable=True),
        sa.Column('input_tokens', sa.BigInteger(), nullable=True),
        sa.Column('output_tokens', sa.BigInteger(), nullable=True),
        sa.Column('retrieval_result_count', sa.Integer(), nullable=True),
        sa.Column('retrieval_scorer', sa.String(500), nullable=True),
        sa.Column('source_count', sa.Integer(), nullable=False),
        sa.Column('cited_source_count', sa.Integer(), nullable=False),
        sa.Column('citation_known', sa.Boolean(), nullable=False),
        sa.Column('feedback_revision', sa.Integer(), nullable=True),
        sa.Column('feedback_rating', sa.String(16), nullable=True),
        sa.Column('feedback_reason_code', sa.String(32), nullable=True),
        sa.Column('feedback_occurred_at', TS, nullable=True),
        sa.Column('conflict', sa.Boolean(), nullable=False),
        sa.Column('conflict_event_ids', JSON, nullable=False),
        sa.Column('content_erased_at', TS, nullable=True),
        sa.Column('updated_at', TS, nullable=False),
        sa.UniqueConstraint('tenant_id', 'installation_id', 'answer_id', name='uq_answers_answer'),
    )
    op.create_index('ix_answers_period', 'answers', ['tenant_id', 'installation_id', 'occurred_at'])

    op.create_table(
        'answer_collections',
        sa.Column('answer_ref', sa.Uuid(), sa.ForeignKey('answers.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('collection', OPAQUE, primary_key=True),
    )
    op.create_index('ix_answer_collections_collection', 'answer_collections', ['collection'])

    op.create_table(
        'answer_sources',
        sa.Column('id', ID, primary_key=True, autoincrement=True),
        sa.Column('answer_ref', sa.Uuid(), sa.ForeignKey('answers.id', ondelete='CASCADE'), nullable=False),
        *_tenant_columns(),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('lineage_id', sa.String(500), nullable=True),
        sa.Column('source_job_id', sa.String(500), nullable=True),
        sa.Column('document_version', sa.String(500), nullable=True),
        sa.Column('citation_id', sa.String(500), nullable=True),
        sa.Column('collection', sa.String(500), nullable=True),
        sa.Column('rank', sa.Integer(), nullable=True),
        sa.Column('score_type', sa.String(500), nullable=True),
        sa.Column('score', sa.Float(), nullable=True),
        sa.Column('used', sa.Boolean(), nullable=True),
        sa.Column('cited', sa.Boolean(), nullable=True),
        sa.Column('metadata', JSON, nullable=False),
        sa.UniqueConstraint('answer_ref', 'position', name='uq_answer_sources_position'),
    )
    op.create_index('ix_answer_sources_answer_ref', 'answer_sources', ['answer_ref'])
    op.create_index('ix_answer_sources_lineage_id', 'answer_sources', ['lineage_id'])

    op.create_table(
        'answer_content',
        sa.Column('id', ID, primary_key=True, autoincrement=True),
        *_tenant_columns(),
        sa.Column('answer_id', sa.Uuid(), nullable=False),
        sa.Column('kind', sa.String(32), nullable=False),
        sa.Column('feedback_revision', sa.Integer(), nullable=False),
        sa.Column('source_event_id', sa.Uuid(), nullable=False),
        sa.Column('ciphertext', sa.Text(), nullable=False),
        sa.Column('created_at', TS, nullable=False),
        sa.Column('expires_at', TS, nullable=False),
        sa.UniqueConstraint(
            'tenant_id', 'installation_id', 'answer_id', 'kind', 'feedback_revision', name='uq_answer_content_kind'
        ),
    )
    op.create_index('ix_answer_content_expires_at', 'answer_content', ['expires_at'])

    op.create_table(
        'feedback_history',
        sa.Column('id', ID, primary_key=True, autoincrement=True),
        *_tenant_columns(),
        sa.Column('answer_id', sa.Uuid(), nullable=False),
        sa.Column('event_id', sa.Uuid(), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('action', sa.String(16), nullable=False),
        sa.Column('rating', sa.String(16), nullable=True),
        sa.Column('reason_code', sa.String(32), nullable=True),
        sa.Column('occurred_at', TS, nullable=False),
        sa.Column('received_at', TS, nullable=False),
        sa.Column('state', sa.String(16), nullable=False),
        sa.UniqueConstraint(
            'tenant_id', 'installation_id', 'answer_id', 'revision', name='uq_feedback_history_revision'
        ),
    )
    op.create_index('ix_feedback_history_state', 'feedback_history', ['state', 'received_at'])

    op.create_table(
        'answer_checks',
        sa.Column('id', sa.Uuid(), primary_key=True),
        *_tenant_columns(),
        sa.Column('answer_id', sa.Uuid(), nullable=False),
        sa.Column('method', sa.String(100), nullable=False),
        sa.Column('method_version', sa.String(100), nullable=False),
        sa.Column('sample_kind', sa.String(16), nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('result', JSON, nullable=True),
        sa.Column('reason', sa.String(500), nullable=True),
        sa.Column('model', sa.String(500), nullable=True),
        sa.Column('cost', sa.Numeric(14, 6), nullable=True),
        sa.Column('cost_currency', sa.String(8), nullable=True),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('duration_ms', sa.BigInteger(), nullable=True),
        sa.Column('created_at', TS, nullable=False),
        sa.Column('finished_at', TS, nullable=True),
    )
    op.create_index('ix_answer_checks_answer', 'answer_checks', ['tenant_id', 'installation_id', 'answer_id'])

    op.create_table(
        'golden_sets',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('tenant_id', OPAQUE, nullable=False),
        sa.Column('name', OPAQUE, nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('k_values', JSON, nullable=False),
        sa.Column('content_hash', sa.String(64), nullable=False),
        sa.Column('created_by_token_id', sa.Uuid(), nullable=True),
        sa.Column('created_at', TS, nullable=False),
        sa.UniqueConstraint('tenant_id', 'name', 'version', name='uq_golden_sets_version'),
    )

    op.create_table(
        'golden_set_cases',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('golden_set_id', sa.Uuid(), sa.ForeignKey('golden_sets.id', ondelete='CASCADE'), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('query_id', OPAQUE, nullable=False),
        sa.Column('question', sa.Text(), nullable=False),
        sa.Column('expected_outcome', sa.String(16), nullable=True),
        sa.Column('expected_lineage_ids', JSON, nullable=False),
        sa.Column('required_facts', JSON, nullable=False),
        sa.Column('labels', JSON, nullable=False),
        sa.Column('case_hash', sa.String(64), nullable=False),
        sa.UniqueConstraint('golden_set_id', 'query_id', name='uq_golden_set_cases_query'),
    )
    op.create_index('ix_golden_set_cases_golden_set_id', 'golden_set_cases', ['golden_set_id'])

    op.create_table(
        'eval_runs',
        sa.Column('id', sa.Uuid(), primary_key=True),
        *_tenant_columns(),
        sa.Column('bot_id', OPAQUE, nullable=False),
        sa.Column(
            'golden_set_id', sa.Uuid(), sa.ForeignKey('golden_sets.id', ondelete='RESTRICT'), nullable=False
        ),
        sa.Column('baseline_id', sa.Uuid(), sa.ForeignKey('eval_runs.id', ondelete='SET NULL'), nullable=True),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('result', sa.String(16), nullable=True),
        sa.Column('config', JSON, nullable=False),
        sa.Column('versions', JSON, nullable=False),
        sa.Column('metrics', JSON, nullable=False),
        sa.Column('comparison', JSON, nullable=True),
        sa.Column('error', sa.String(500), nullable=True),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('case_attempts', JSON, nullable=False),
        sa.Column('created_by_token_id', sa.Uuid(), nullable=True),
        sa.Column('created_at', TS, nullable=False),
        sa.Column('started_at', TS, nullable=True),
        sa.Column('finished_at', TS, nullable=True),
        sa.Column('cancel_requested_at', TS, nullable=True),
    )
    op.create_index('ix_eval_runs_tenant', 'eval_runs', ['tenant_id', 'installation_id', 'created_at'])
    op.create_index('ix_eval_runs_due', 'eval_runs', ['status', 'created_at'])
    op.create_index('ix_eval_runs_golden_set_id', 'eval_runs', ['golden_set_id'])

    op.create_table(
        'eval_run_collections',
        sa.Column('run_id', sa.Uuid(), sa.ForeignKey('eval_runs.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('collection', sa.String(500), primary_key=True),
    )

    op.create_table(
        'eval_targets',
        sa.Column('installation_id', OPAQUE, primary_key=True),
        sa.Column('blocked_until', TS, nullable=True),
        sa.Column('last_request_at', TS, nullable=True),
    )

    op.create_table(
        'eval_results',
        sa.Column('id', ID, primary_key=True, autoincrement=True),
        sa.Column('run_id', sa.Uuid(), sa.ForeignKey('eval_runs.id', ondelete='CASCADE'), nullable=False),
        sa.Column(
            'case_id', sa.Uuid(), sa.ForeignKey('golden_set_cases.id', ondelete='RESTRICT'), nullable=False
        ),
        sa.Column('query_id', OPAQUE, nullable=False),
        sa.Column('case_hash', sa.String(64), nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('answer_id', sa.Uuid(), nullable=True),
        sa.Column('outcome', sa.String(16), nullable=True),
        sa.Column('outcome_matched', sa.Boolean(), nullable=True),
        sa.Column('comparable', sa.Boolean(), nullable=False),
        sa.Column('search_hits', JSON, nullable=False),
        sa.Column('chat_sources', JSON, nullable=False),
        sa.Column('metrics', JSON, nullable=False),
        sa.Column('versions', JSON, nullable=False),
        sa.Column('required_facts_status', sa.String(16), nullable=False),
        sa.Column('search_latency_ms', sa.BigInteger(), nullable=True),
        sa.Column('chat_latency_ms', sa.BigInteger(), nullable=True),
        sa.Column('error', sa.String(500), nullable=True),
        sa.Column('created_at', TS, nullable=False),
        sa.UniqueConstraint('run_id', 'case_id', name='uq_eval_results_case'),
    )
    op.create_index('ix_eval_results_run_id', 'eval_results', ['run_id'])
    op.create_index('ix_eval_results_answer', 'eval_results', ['answer_id'])

    op.create_table(
        'erasure_markers',
        sa.Column('id', ID, primary_key=True, autoincrement=True),
        *_tenant_columns(),
        sa.Column('answer_id', sa.Uuid(), nullable=False),
        sa.Column('scope', sa.String(16), nullable=False),
        sa.Column('event_id', sa.Uuid(), nullable=False),
        sa.Column('requested_at', TS, nullable=False),
        sa.Column('created_at', TS, nullable=False),
        sa.Column('applied_at', TS, nullable=True),
        sa.UniqueConstraint('tenant_id', 'installation_id', 'answer_id', 'scope', name='uq_erasure_markers_scope'),
    )


def downgrade() -> None:
    op.drop_table('erasure_markers')
    op.drop_index('ix_eval_results_answer', table_name='eval_results')
    op.drop_index('ix_eval_results_run_id', table_name='eval_results')
    op.drop_table('eval_results')
    op.drop_table('eval_targets')
    op.drop_table('eval_run_collections')
    op.drop_index('ix_eval_runs_golden_set_id', table_name='eval_runs')
    op.drop_index('ix_eval_runs_due', table_name='eval_runs')
    op.drop_index('ix_eval_runs_tenant', table_name='eval_runs')
    op.drop_table('eval_runs')
    op.drop_index('ix_golden_set_cases_golden_set_id', table_name='golden_set_cases')
    op.drop_table('golden_set_cases')
    op.drop_table('golden_sets')
    op.drop_index('ix_answer_checks_answer', table_name='answer_checks')
    op.drop_table('answer_checks')
    op.drop_index('ix_feedback_history_state', table_name='feedback_history')
    op.drop_table('feedback_history')
    op.drop_index('ix_answer_content_expires_at', table_name='answer_content')
    op.drop_table('answer_content')
    op.drop_index('ix_answer_sources_lineage_id', table_name='answer_sources')
    op.drop_index('ix_answer_sources_answer_ref', table_name='answer_sources')
    op.drop_table('answer_sources')
    op.drop_index('ix_answer_collections_collection', table_name='answer_collections')
    op.drop_table('answer_collections')
    op.drop_index('ix_answers_period', table_name='answers')
    op.drop_table('answers')
    op.drop_index('ix_processing_jobs_due', table_name='processing_jobs')
    op.drop_table('processing_jobs')
    op.drop_index('ix_event_inbox_content_received', table_name='event_inbox')
    op.drop_index('ix_event_inbox_answer', table_name='event_inbox')
    op.drop_table('event_inbox')
    op.drop_index('ix_api_tokens_tenant_id', table_name='api_tokens')
    op.drop_table('api_tokens')
