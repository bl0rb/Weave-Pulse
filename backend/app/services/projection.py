import hashlib
import logging
import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any

from cryptography.fernet import InvalidToken
from sqlalchemy import delete, exists, select, text, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto import decrypt_content, encrypt_content
from app.models.models import (
    Answer,
    AnswerCheck,
    AnswerCollection,
    AnswerContent,
    AnswerMetadata,
    AnswerSource,
    ErasureMarker,
    EvalResult,
    EvalRun,
    EventInbox,
    FeedbackHistory,
)
from app.services.access import answer_metadata_entries
from app.services.event_validation import ERASURE_EVENT, FEEDBACK_EVENTS, TERMINAL_EVENTS
from app.services.ingest import erasure_scopes

logger = logging.getLogger(__name__)

TERMINAL_STATUS = {
    'weave.answer.completed': 'completed',
    'weave.answer.failed': 'failed',
    'weave.answer.cancelled': 'cancelled',
}
NONE_COLLECTION = '__none__'
ANSWER_CONTENT_KINDS = ('question', 'answer', 'passages')
FEEDBACK_PENDING = 'pending'
FEEDBACK_ATTACHED = 'attached'
FEEDBACK_ORPHANED = 'orphaned'

INBOX_PROCESSED = 'processed'
INBOX_SUPPRESSED = 'suppressed'
INBOX_CONFLICT = 'conflict'


def lock_answer(db: Session, tenant_id: str, installation_id: str, answer_id: uuid.UUID) -> None:
    if db.get_bind().dialect.name != 'postgresql':
        return
    digest = hashlib.sha256(f'{tenant_id}\x1f{installation_id}\x1f{answer_id}'.encode('utf-8')).digest()
    key = int.from_bytes(digest[:8], 'big', signed=True)
    db.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': key})


def _answer_key(model, tenant_id: str, installation_id: str, answer_id: uuid.UUID) -> tuple:
    return (model.tenant_id == tenant_id, model.installation_id == installation_id, model.answer_id == answer_id)


def find_answer(db: Session, tenant_id: str, installation_id: str, answer_id: uuid.UUID) -> Answer | None:
    return db.scalar(select(Answer).where(*_answer_key(Answer, tenant_id, installation_id, answer_id)))


def _store_content(
    db: Session, inbox: EventInbox, kind: str, value: Any, now: datetime, *, feedback_revision: int = 0
) -> None:
    present = db.scalar(
        select(exists().where(
            *_answer_key(AnswerContent, inbox.tenant_id, inbox.installation_id, inbox.answer_id),
            AnswerContent.kind == kind,
            AnswerContent.feedback_revision == feedback_revision,
        ))
    )
    if present:
        return
    db.add(AnswerContent(
        tenant_id=inbox.tenant_id,
        installation_id=inbox.installation_id,
        answer_id=inbox.answer_id,
        kind=kind,
        feedback_revision=feedback_revision,
        source_event_id=inbox.event_id,
        ciphertext=encrypt_content(value),
        created_at=now,
        expires_at=now + timedelta(days=settings.content_retention_days),
    ))


def _apply_current_feedback(answer: Answer, rows: Iterable[FeedbackHistory]) -> None:
    for row in rows:
        if answer.feedback_revision is not None and row.revision <= answer.feedback_revision:
            continue
        answer.feedback_revision = row.revision
        answer.feedback_rating = row.rating if row.action == 'upserted' else None
        answer.feedback_reason_code = row.reason_code if row.action == 'upserted' else None
        answer.feedback_occurred_at = row.occurred_at


def _is_benchmark_answer(db: Session, tenant_id: str, installation_id: str, answer_id: uuid.UUID) -> bool:
    return bool(db.scalar(
        select(exists().where(
            EvalResult.answer_id == answer_id,
            EvalResult.run_id == EvalRun.id,
            EvalRun.tenant_id == tenant_id,
            EvalRun.installation_id == installation_id,
        ))
    ))


def mark_benchmark_answers(db: Session, tenant_id: str, installation_id: str, answer_ids: Iterable[uuid.UUID]) -> int:
    ids = list(answer_ids)
    if not ids:
        return 0
    result = db.execute(
        update(Answer)
        .where(Answer.tenant_id == tenant_id, Answer.installation_id == installation_id, Answer.answer_id.in_(ids))
        .values(is_benchmark=True)
    )
    return result.rowcount or 0


def _content_erased_at(db: Session, inbox: EventInbox, now: datetime) -> datetime | None:
    marker = db.scalar(
        select(ErasureMarker).where(
            *_answer_key(ErasureMarker, inbox.tenant_id, inbox.installation_id, inbox.answer_id),
            ErasureMarker.scope == 'content',
        )
    )
    if marker is None:
        return None
    return marker.applied_at or now


def _record_conflict(answer: Answer, inbox: EventInbox, now: datetime) -> None:
    event_id = str(inbox.event_id)
    if event_id not in answer.conflict_event_ids:
        answer.conflict = True
        answer.conflict_event_ids = [*answer.conflict_event_ids, event_id]
        answer.updated_at = now


def _decrypt_inbox_content(inbox: EventInbox) -> dict[str, Any] | None:
    try:
        return decrypt_content(inbox.content_encrypted)
    except InvalidToken:
        logger.error('content of event %s cannot be decrypted, projecting without it', inbox.event_id)
        return None


def _project_terminal(
    db: Session, inbox: EventInbox, envelope: dict[str, Any], content: dict[str, Any] | None, now: datetime
) -> str:
    existing = find_answer(db, inbox.tenant_id, inbox.installation_id, inbox.answer_id)
    if existing is not None:
        if existing.terminal_event_id == inbox.event_id:
            return INBOX_PROCESSED
        _record_conflict(existing, inbox, now)
        return INBOX_CONFLICT

    data = envelope['data']
    retrieval = data.get('retrieval') or {}
    sources = data.get('sources') or []
    collection_scope = list(envelope['collection_scope']) or [NONE_COLLECTION]
    answer = Answer(
        tenant_id=inbox.tenant_id,
        installation_id=inbox.installation_id,
        answer_id=inbox.answer_id,
        terminal_event_id=inbox.event_id,
        status=TERMINAL_STATUS[inbox.event_name],
        occurred_at=inbox.occurred_at,
        received_at=inbox.received_at,
        schema_version=inbox.schema_version,
        purpose=envelope['purpose'],
        profile=envelope['profile'],
        run_id=envelope.get('run_id'),
        query_id=envelope.get('query_id'),
        is_benchmark=envelope['purpose'] == 'benchmark'
        or _is_benchmark_answer(db, inbox.tenant_id, inbox.installation_id, inbox.answer_id),
        trace_id=envelope.get('trace_id'),
        collection_scope=collection_scope,
        channel=data['channel'],
        bot_id=data['bot_id'],
        bot_version=data.get('bot_version'),
        model=data.get('model'),
        index_version=data.get('index_version'),
        outcome=data.get('outcome'),
        guard_reason=data.get('guard_reason'),
        error_code=data.get('error_code'),
        stage=data.get('stage'),
        duration_ms=data.get('duration_ms'),
        ttft_ms=data.get('ttft_ms'),
        input_tokens=data.get('input_tokens'),
        output_tokens=data.get('output_tokens'),
        retrieval_result_count=retrieval.get('result_count'),
        retrieval_scorer=retrieval.get('scorer'),
        source_count=len(sources),
        cited_source_count=sum(1 for source in sources if source.get('cited') is True),
        citation_known=any(source.get('cited') is not None for source in sources),
        conflict=False,
        conflict_event_ids=[],
        content_erased_at=_content_erased_at(db, inbox, now),
        updated_at=now,
    )
    answer.collections = [AnswerCollection(collection=name) for name in collection_scope]
    answer.sources = [
        AnswerSource(
            tenant_id=inbox.tenant_id,
            installation_id=inbox.installation_id,
            position=position,
            lineage_id=source.get('lineage_id'),
            source_job_id=source.get('source_job_id'),
            document_version=source.get('document_version'),
            citation_id=source.get('citation_id'),
            collection=source.get('collection'),
            rank=source.get('rank'),
            score_type=source.get('score_type'),
            score=source.get('score'),
            used=source.get('used'),
            cited=source.get('cited'),
            source_metadata=dict(source.get('metadata') or {}),
        )
        for position, source in enumerate(sources)
    ]
    answer.metadata_entries = [
        AnswerMetadata(key=key, value=value)
        for key, value in answer_metadata_entries(source.get('metadata') or {} for source in sources)
    ]
    db.add(answer)
    db.flush()

    parked = list(db.scalars(
        select(FeedbackHistory)
        .where(
            *_answer_key(FeedbackHistory, inbox.tenant_id, inbox.installation_id, inbox.answer_id),
            FeedbackHistory.state.in_((FEEDBACK_PENDING, FEEDBACK_ORPHANED)),
        )
        .order_by(FeedbackHistory.revision)
    ))
    for row in parked:
        row.state = FEEDBACK_ATTACHED
    _apply_current_feedback(answer, parked)

    if content:
        for kind in ANSWER_CONTENT_KINDS:
            if kind in content:
                _store_content(db, inbox, kind, content[kind], now)
    return INBOX_PROCESSED


def _project_feedback(
    db: Session, inbox: EventInbox, envelope: dict[str, Any], content: dict[str, Any] | None, now: datetime
) -> str:
    data = envelope['data']
    revision = data['revision']
    taken = db.scalar(
        select(FeedbackHistory.event_id).where(
            *_answer_key(FeedbackHistory, inbox.tenant_id, inbox.installation_id, inbox.answer_id),
            FeedbackHistory.revision == revision,
        )
    )
    if taken == inbox.event_id:
        return INBOX_PROCESSED
    answer = find_answer(db, inbox.tenant_id, inbox.installation_id, inbox.answer_id)
    if taken is not None:
        if answer is not None:
            _record_conflict(answer, inbox, now)
        return INBOX_CONFLICT

    upserted = inbox.event_name == 'weave.feedback.upserted'
    row = FeedbackHistory(
        tenant_id=inbox.tenant_id,
        installation_id=inbox.installation_id,
        answer_id=inbox.answer_id,
        event_id=inbox.event_id,
        revision=revision,
        action='upserted' if upserted else 'deleted',
        rating=data.get('rating') if upserted else None,
        reason_code=data.get('reason_code') if upserted else None,
        occurred_at=inbox.occurred_at,
        received_at=inbox.received_at,
        state=FEEDBACK_ATTACHED if answer is not None else FEEDBACK_PENDING,
        purpose=envelope['purpose'],
    )
    db.add(row)
    if answer is not None:
        _apply_current_feedback(answer, [row])
        answer.updated_at = now
    if content and 'feedback_text' in content:
        _store_content(db, inbox, 'feedback_text', content['feedback_text'], now, feedback_revision=revision)
    return INBOX_PROCESSED


def apply_erasure(
    db: Session, tenant_id: str, installation_id: str, answer_id: uuid.UUID, scope: str, now: datetime
) -> None:
    db.execute(delete(AnswerContent).where(*_answer_key(AnswerContent, tenant_id, installation_id, answer_id)))
    db.execute(
        update(EventInbox)
        .where(*_answer_key(EventInbox, tenant_id, installation_id, answer_id))
        .values(content_encrypted=None)
    )
    if scope == 'all':
        answer_refs = select(Answer.id).where(*_answer_key(Answer, tenant_id, installation_id, answer_id))
        db.execute(delete(AnswerSource).where(AnswerSource.answer_ref.in_(answer_refs)))
        db.execute(delete(AnswerCollection).where(AnswerCollection.answer_ref.in_(answer_refs)))
        db.execute(delete(AnswerMetadata).where(AnswerMetadata.answer_ref.in_(answer_refs)))
        db.execute(delete(Answer).where(*_answer_key(Answer, tenant_id, installation_id, answer_id)))
        db.execute(delete(FeedbackHistory).where(*_answer_key(FeedbackHistory, tenant_id, installation_id, answer_id)))
        db.execute(delete(AnswerCheck).where(*_answer_key(AnswerCheck, tenant_id, installation_id, answer_id)))
        db.execute(
            update(EventInbox)
            .where(*_answer_key(EventInbox, tenant_id, installation_id, answer_id))
            .values(payload=None)
        )
    else:
        db.execute(
            update(AnswerCheck)
            .where(*_answer_key(AnswerCheck, tenant_id, installation_id, answer_id))
            .values(result=None, reason=None)
        )
        db.execute(
            update(Answer)
            .where(*_answer_key(Answer, tenant_id, installation_id, answer_id), Answer.content_erased_at.is_(None))
            .values(content_erased_at=now)
        )
    db.execute(
        update(ErasureMarker)
        .where(*_answer_key(ErasureMarker, tenant_id, installation_id, answer_id), ErasureMarker.scope == scope)
        .values(applied_at=now)
    )


def project_inbox_event(db: Session, inbox: EventInbox, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    lock_answer(db, inbox.tenant_id, inbox.installation_id, inbox.answer_id)
    db.refresh(inbox)
    envelope = inbox.payload
    if envelope is None:
        status = INBOX_SUPPRESSED
    elif inbox.event_name == ERASURE_EVENT:
        apply_erasure(db, inbox.tenant_id, inbox.installation_id, inbox.answer_id, envelope['data']['scope'], now)
        db.refresh(inbox)
        status = INBOX_PROCESSED
    else:
        scopes = erasure_scopes(db, inbox.tenant_id, inbox.installation_id, inbox.answer_id)
        if 'all' in scopes:
            status = INBOX_SUPPRESSED
        else:
            content = None
            if inbox.content_encrypted and 'content' not in scopes:
                content = _decrypt_inbox_content(inbox)
            if inbox.event_name in TERMINAL_EVENTS:
                status = _project_terminal(db, inbox, envelope, content, now)
            elif inbox.event_name in FEEDBACK_EVENTS:
                status = _project_feedback(db, inbox, envelope, content, now)
            else:
                raise ValueError(f'unsupported event {inbox.event_name}')
    inbox.payload = None
    inbox.content_encrypted = None
    inbox.status = status
    inbox.processed_at = now
    return status


def orphan_pending_feedback(db: Session, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=settings.pending_feedback_ttl_hours)
    result = db.execute(
        update(FeedbackHistory)
        .where(FeedbackHistory.state == FEEDBACK_PENDING, FeedbackHistory.received_at < cutoff)
        .values(state=FEEDBACK_ORPHANED)
    )
    return result.rowcount or 0


def purge_expired_content(db: Session, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    result = db.execute(delete(AnswerContent).where(AnswerContent.expires_at < now))
    return result.rowcount or 0


def purge_expired_inbox_content(db: Session, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=settings.content_retention_days)
    result = db.execute(
        update(EventInbox)
        .where(EventInbox.content_encrypted.is_not(None), EventInbox.received_at < cutoff)
        .values(content_encrypted=None)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount or 0
