import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base

JSONType = JSON().with_variant(JSONB(), 'postgresql')
IdType = BigInteger().with_variant(Integer(), 'sqlite')

OPAQUE_ID_LENGTH = 200
METADATA_KEY_LENGTH = 500


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ApiToken(Base):
    __tablename__ = 'api_tokens'

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    token_sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False, index=True)
    installation_id: Mapped[str | None] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=True)
    scopes: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    allowed_collections: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EventInbox(Base):
    __tablename__ = 'event_inbox'
    __table_args__ = (
        UniqueConstraint('tenant_id', 'installation_id', 'event_id', name='uq_event_inbox_event'),
        Index('ix_event_inbox_answer', 'tenant_id', 'installation_id', 'answer_id'),
        Index(
            'ix_event_inbox_content_received',
            'received_at',
            postgresql_where=text('content_encrypted IS NOT NULL'),
            sqlite_where=text('content_encrypted IS NOT NULL'),
        ),
    )

    id: Mapped[int] = mapped_column(IdType, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    installation_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    event_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    answer_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    event_name: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(16), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    transport: Mapped[str] = mapped_column(String(16), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default='pending')
    payload: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    content_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProcessingJob(Base):
    __tablename__ = 'processing_jobs'
    __table_args__ = (Index('ix_processing_jobs_due', 'status', 'available_at'),)

    id: Mapped[int] = mapped_column(IdType, primary_key=True, autoincrement=True)
    inbox_id: Mapped[int] = mapped_column(
        IdType, ForeignKey('event_inbox.id', ondelete='CASCADE'), nullable=False, unique=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default='pending')
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    inbox: Mapped[EventInbox] = relationship()


class Answer(Base):
    __tablename__ = 'answers'
    __table_args__ = (
        UniqueConstraint('tenant_id', 'installation_id', 'answer_id', name='uq_answers_answer'),
        Index('ix_answers_period', 'tenant_id', 'installation_id', 'occurred_at'),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    installation_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    answer_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    terminal_event_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(16), nullable=False)
    purpose: Mapped[str] = mapped_column(String(16), nullable=False)
    profile: Mapped[str] = mapped_column(String(16), nullable=False)
    run_id: Mapped[str | None] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=True)
    query_id: Mapped[str | None] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=True)
    is_benchmark: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    trace_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    collection_scope: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    bot_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    bot_version: Mapped[str | None] = mapped_column(String(500), nullable=True)
    model: Mapped[str | None] = mapped_column(String(500), nullable=True)
    index_version: Mapped[str | None] = mapped_column(String(500), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)
    guard_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    stage: Mapped[str | None] = mapped_column(String(16), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ttft_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    retrieval_result_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retrieval_scorer: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cited_source_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    citation_known: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    feedback_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    feedback_rating: Mapped[str | None] = mapped_column(String(16), nullable=True)
    feedback_reason_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    feedback_occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    conflict: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    conflict_event_ids: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    content_erased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    sources: Mapped[list['AnswerSource']] = relationship(
        back_populates='answer', cascade='all, delete-orphan', passive_deletes=True, order_by='AnswerSource.position'
    )
    collections: Mapped[list['AnswerCollection']] = relationship(
        back_populates='answer', cascade='all, delete-orphan', passive_deletes=True
    )
    metadata_entries: Mapped[list['AnswerMetadata']] = relationship(
        back_populates='answer', cascade='all, delete-orphan', passive_deletes=True
    )


class AnswerCollection(Base):
    __tablename__ = 'answer_collections'
    __table_args__ = (Index('ix_answer_collections_collection', 'collection'),)

    answer_ref: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey('answers.id', ondelete='CASCADE'), primary_key=True
    )
    collection: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), primary_key=True)

    answer: Mapped[Answer] = relationship(back_populates='collections')


class AnswerMetadata(Base):
    __tablename__ = 'answer_metadata'
    __table_args__ = (Index('ix_answer_metadata_answer_key', 'answer_ref', 'key'),)

    id: Mapped[int] = mapped_column(IdType, primary_key=True, autoincrement=True)
    answer_ref: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey('answers.id', ondelete='CASCADE'), nullable=False
    )
    key: Mapped[str] = mapped_column(String(METADATA_KEY_LENGTH), nullable=False)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)

    answer: Mapped[Answer] = relationship(back_populates='metadata_entries')


class AnswerSource(Base):
    __tablename__ = 'answer_sources'
    __table_args__ = (UniqueConstraint('answer_ref', 'position', name='uq_answer_sources_position'),)

    id: Mapped[int] = mapped_column(IdType, primary_key=True, autoincrement=True)
    answer_ref: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey('answers.id', ondelete='CASCADE'), nullable=False, index=True
    )
    tenant_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    installation_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    lineage_id: Mapped[str | None] = mapped_column(String(500), nullable=True, index=True)
    source_job_id: Mapped[str | None] = mapped_column(String(500), nullable=True)
    document_version: Mapped[str | None] = mapped_column(String(500), nullable=True)
    citation_id: Mapped[str | None] = mapped_column(String(500), nullable=True)
    collection: Mapped[str | None] = mapped_column(String(500), nullable=True)
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    score_type: Mapped[str | None] = mapped_column(String(500), nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    used: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    cited: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    source_metadata: Mapped[dict] = mapped_column('metadata', JSONType, nullable=False, default=dict)

    answer: Mapped[Answer] = relationship(back_populates='sources')


class AnswerContent(Base):
    __tablename__ = 'answer_content'
    __table_args__ = (
        UniqueConstraint(
            'tenant_id', 'installation_id', 'answer_id', 'kind', 'feedback_revision', name='uq_answer_content_kind'
        ),
    )

    id: Mapped[int] = mapped_column(IdType, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    installation_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    answer_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    feedback_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_event_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class FeedbackHistory(Base):
    __tablename__ = 'feedback_history'
    __table_args__ = (
        UniqueConstraint('tenant_id', 'installation_id', 'answer_id', 'revision', name='uq_feedback_history_revision'),
        Index('ix_feedback_history_state', 'state', 'received_at'),
    )

    id: Mapped[int] = mapped_column(IdType, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    installation_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    answer_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    event_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    rating: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reason_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    purpose: Mapped[str] = mapped_column(
        String(16), nullable=False, default='production', server_default='production'
    )


class AnswerCheck(Base):
    __tablename__ = 'answer_checks'
    __table_args__ = (Index('ix_answer_checks_answer', 'tenant_id', 'installation_id', 'answer_id'),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    installation_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    answer_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    method: Mapped[str] = mapped_column(String(100), nullable=False)
    method_version: Mapped[str] = mapped_column(String(100), nullable=False)
    sample_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default='pending')
    result: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    model: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cost: Mapped[float | None] = mapped_column(Numeric(14, 6), nullable=True)
    cost_currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class GoldenSet(Base):
    __tablename__ = 'golden_sets'
    __table_args__ = (UniqueConstraint('tenant_id', 'name', 'version', name='uq_golden_sets_version'),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    name: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    k_values: Mapped[list[int]] = mapped_column(JSONType, nullable=False, default=lambda: [1, 3, 5, 10])
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by_token_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    cases: Mapped[list['GoldenSetCase']] = relationship(
        back_populates='golden_set',
        cascade='all, delete-orphan',
        passive_deletes=True,
        order_by='GoldenSetCase.position',
    )


class GoldenSetCase(Base):
    __tablename__ = 'golden_set_cases'
    __table_args__ = (UniqueConstraint('golden_set_id', 'query_id', name='uq_golden_set_cases_query'),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    golden_set_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey('golden_sets.id', ondelete='CASCADE'), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    query_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    expected_outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)
    expected_lineage_ids: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    required_facts: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    labels: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    case_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    golden_set: Mapped[GoldenSet] = relationship(back_populates='cases')


class EvalRun(Base):
    __tablename__ = 'eval_runs'
    __table_args__ = (
        Index('ix_eval_runs_tenant', 'tenant_id', 'installation_id', 'created_at'),
        Index('ix_eval_runs_due', 'status', 'created_at'),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    installation_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    bot_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    golden_set_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey('golden_sets.id', ondelete='RESTRICT'), nullable=False, index=True
    )
    baseline_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey('eval_runs.id', ondelete='SET NULL'), nullable=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default='queued')
    result: Mapped[str | None] = mapped_column(String(16), nullable=True)
    config: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    versions: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    metrics: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    comparison: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    case_attempts: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    created_by_token_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    golden_set: Mapped[GoldenSet] = relationship()
    results: Mapped[list['EvalResult']] = relationship(
        back_populates='run', cascade='all, delete-orphan', passive_deletes=True
    )
    collections: Mapped[list['EvalRunCollection']] = relationship(
        cascade='all, delete-orphan', passive_deletes=True
    )


class EvalRunCollection(Base):
    __tablename__ = 'eval_run_collections'

    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey('eval_runs.id', ondelete='CASCADE'), primary_key=True
    )
    collection: Mapped[str] = mapped_column(String(500), primary_key=True)


class EvalReport(Base):
    __tablename__ = 'eval_reports'

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey('eval_runs.id', ondelete='CASCADE'), nullable=False, index=True
    )
    token_sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_by_token_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)

    run: Mapped[EvalRun] = relationship()


class EvalTarget(Base):
    __tablename__ = 'eval_targets'

    installation_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), primary_key=True)
    blocked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_request_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EvalResult(Base):
    __tablename__ = 'eval_results'
    __table_args__ = (
        UniqueConstraint('run_id', 'case_id', name='uq_eval_results_case'),
        Index('ix_eval_results_answer', 'answer_id'),
    )

    id: Mapped[int] = mapped_column(IdType, primary_key=True, autoincrement=True)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey('eval_runs.id', ondelete='CASCADE'), nullable=False, index=True
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey('golden_set_cases.id', ondelete='RESTRICT'), nullable=False, index=True
    )
    query_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    case_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    answer_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)
    outcome_matched: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    comparable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    search_hits: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    chat_sources: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    metrics: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    versions: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    required_facts_status: Mapped[str] = mapped_column(String(16), nullable=False, default='not_applicable')
    search_latency_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    chat_latency_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    run: Mapped[EvalRun] = relationship(back_populates='results')


class ErasureMarker(Base):
    __tablename__ = 'erasure_markers'
    __table_args__ = (
        UniqueConstraint('tenant_id', 'installation_id', 'answer_id', 'scope', name='uq_erasure_markers_scope'),
    )

    id: Mapped[int] = mapped_column(IdType, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    installation_id: Mapped[str] = mapped_column(String(OPAQUE_ID_LENGTH), nullable=False)
    answer_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    event_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
