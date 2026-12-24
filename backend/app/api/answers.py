import base64
import binascii
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, not_, or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.events import error_response
from app.core.auth import Principal, require_scope
from app.core.crypto import decrypt_content
from app.core.db import get_db
from app.models.models import OPAQUE_ID_LENGTH, Answer, AnswerCheck, AnswerContent, ErasureMarker, FeedbackHistory
from app.services.access import (
    AnswerFilters,
    FilterRejected,
    answer_filter_clauses,
    answer_filter_params,
    as_utc,
    metadata_filter_clauses,
    production_answers,
    utc_iso,
    validate_filters,
    visible_answer_clauses,
)
from app.services.metrics import KNOWN_RATINGS, POSITIVE_RATINGS

logger = logging.getLogger(__name__)

router = APIRouter()

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200
MAX_CURSOR_LENGTH = 200
NEGATIVE_RATINGS = tuple(rating for rating in KNOWN_RATINGS if rating not in POSITIVE_RATINGS)


def encode_cursor(answer: Answer) -> str:
    raw = json.dumps([utc_iso(answer.occurred_at), str(answer.id)], separators=(',', ':')).encode('utf-8')
    return base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        padded = cursor + '=' * (-len(cursor) % 4)
        occurred_at, answer_ref = json.loads(base64.urlsafe_b64decode(padded.encode('ascii')))
        return as_utc(datetime.fromisoformat(occurred_at)), uuid.UUID(answer_ref)
    except (binascii.Error, UnicodeError, ValueError, TypeError, AttributeError, OverflowError) as exc:
        raise FilterRejected(400, 'invalid_cursor', 'Cursor is not valid') from exc


def answer_summary(answer: Answer) -> dict[str, Any]:
    return {
        'answer_id': str(answer.answer_id),
        'installation_id': answer.installation_id,
        'status': answer.status,
        'occurred_at': utc_iso(answer.occurred_at),
        'purpose': answer.purpose,
        'is_benchmark': answer.is_benchmark,
        'collection_scope': list(answer.collection_scope or ()),
        'channel': answer.channel,
        'bot_id': answer.bot_id,
        'model': answer.model,
        'index_version': answer.index_version,
        'outcome': answer.outcome,
        'error_code': answer.error_code,
        'stage': answer.stage,
        'duration_ms': answer.duration_ms,
        'ttft_ms': answer.ttft_ms,
        'source_count': answer.source_count,
        'cited_source_count': answer.cited_source_count,
        'citation_known': answer.citation_known,
        'feedback': {
            'revision': answer.feedback_revision,
            'rating': answer.feedback_rating,
            'reason_code': answer.feedback_reason_code,
            'occurred_at': utc_iso(answer.feedback_occurred_at),
        },
        'conflict': answer.conflict,
    }


@router.get('/v1/answers')
def list_answers(
    filters: AnswerFilters = Depends(answer_filter_params),
    outcome: Literal['answered', 'clarify', 'no_context', 'refused', 'other'] | None = Query(None),
    rating: Literal['helpful', 'wrong', 'outdated', 'negative'] | None = Query(None),
    scope: Literal['production', 'benchmark', 'all'] = Query('all'),
    cursor: str | None = Query(None, min_length=1, max_length=MAX_CURSOR_LENGTH),
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    principal: Principal = Depends(require_scope('answers:read')),
    db: Session = Depends(get_db),
):
    try:
        filters = validate_filters(principal, filters)
        position = decode_cursor(cursor) if cursor else None
    except FilterRejected as exc:
        return error_response(exc.status_code, exc.code, exc.detail)

    query = select(Answer).where(
        *visible_answer_clauses(principal), *answer_filter_clauses(filters), *metadata_filter_clauses(filters)
    )
    if outcome is not None:
        query = query.where(Answer.outcome == outcome)
    if rating is not None:
        query = query.where(Answer.feedback_rating.in_(NEGATIVE_RATINGS if rating == 'negative' else (rating,)))
    if scope != 'all':
        query = query.where(production_answers() if scope == 'production' else not_(production_answers()))
    if position is not None:
        occurred_at, answer_ref = position
        query = query.where(
            or_(Answer.occurred_at < occurred_at, and_(Answer.occurred_at == occurred_at, Answer.id < answer_ref))
        )
    items = list(db.scalars(query.order_by(Answer.occurred_at.desc(), Answer.id.desc()).limit(limit + 1)))

    next_cursor = encode_cursor(items[limit - 1]) if len(items) > limit else None
    return {'items': [answer_summary(answer) for answer in items[:limit]], 'next_cursor': next_cursor}


def _source_detail(source) -> dict[str, Any]:
    return {
        'position': source.position,
        'lineage_id': source.lineage_id,
        'source_job_id': source.source_job_id,
        'document_version': source.document_version,
        'citation_id': source.citation_id,
        'collection': source.collection,
        'rank': source.rank,
        'score_type': source.score_type,
        'score': source.score,
        'used': source.used,
        'cited': source.cited,
        'metadata': dict(source.source_metadata or {}),
    }


def _check_detail(check: AnswerCheck, include_content: bool) -> dict[str, Any]:
    detail = {
        'id': str(check.id),
        'method': check.method,
        'method_version': check.method_version,
        'sample_kind': check.sample_kind,
        'status': check.status,
        'model': check.model,
        'cost': float(check.cost) if check.cost is not None else None,
        'cost_currency': check.cost_currency,
        'attempts': check.attempts,
        'duration_ms': check.duration_ms,
        'created_at': utc_iso(check.created_at),
        'finished_at': utc_iso(check.finished_at),
    }
    if include_content:
        detail.update(result=check.result, reason=check.reason)
    return detail


def _answer_content(db: Session, answer: Answer, now: datetime) -> dict[str, Any]:
    rows = db.scalars(
        select(AnswerContent)
        .where(
            AnswerContent.tenant_id == answer.tenant_id,
            AnswerContent.installation_id == answer.installation_id,
            AnswerContent.answer_id == answer.answer_id,
            AnswerContent.expires_at > now,
        )
        .order_by(AnswerContent.kind, AnswerContent.feedback_revision)
    )
    content: dict[str, Any] = {}
    for row in rows:
        try:
            value = decrypt_content(row.ciphertext)
        except InvalidToken:
            logger.error('content %s of answer %s cannot be decrypted, omitting it', row.kind, answer.answer_id)
            continue
        if row.kind == 'feedback_text':
            content.setdefault('feedback_text', {})[str(row.feedback_revision)] = value
        else:
            content[row.kind] = value
    return content


@router.get('/v1/answers/{answer_id}')
def get_answer(
    answer_id: uuid.UUID,
    installation_id: str | None = Query(None, min_length=1, max_length=OPAQUE_ID_LENGTH),
    include_content: bool = Query(False),
    principal: Principal = Depends(require_scope('answers:read')),
    db: Session = Depends(get_db),
):
    if include_content and 'content:read' not in principal.scopes:
        return error_response(403, 'content_scope_required', 'Scope content:read required')
    try:
        validate_filters(principal, AnswerFilters(installation_id=installation_id))
    except FilterRejected as exc:
        return error_response(exc.status_code, exc.code, exc.detail)

    matches = list(db.scalars(
        select(Answer)
        .where(
            *visible_answer_clauses(principal),
            *answer_filter_clauses(AnswerFilters(installation_id=installation_id)),
            Answer.answer_id == answer_id,
        )
        .options(selectinload(Answer.sources))
    ))
    matches = [answer for answer in matches if principal.can_read_scope(answer.collection_scope)]
    if not matches:
        return error_response(404, 'not_found', 'Answer not found')
    if len(matches) > 1:
        return error_response(409, 'installation_required', 'answer_id exists in several installations')
    answer = matches[0]
    content_erased_at = answer.content_erased_at or db.scalar(
        select(ErasureMarker.created_at).where(
            ErasureMarker.tenant_id == answer.tenant_id,
            ErasureMarker.installation_id == answer.installation_id,
            ErasureMarker.answer_id == answer.answer_id,
            ErasureMarker.scope == 'content',
        )
    )

    history = db.scalars(
        select(FeedbackHistory)
        .where(
            FeedbackHistory.tenant_id == answer.tenant_id,
            FeedbackHistory.installation_id == answer.installation_id,
            FeedbackHistory.answer_id == answer.answer_id,
        )
        .order_by(FeedbackHistory.revision)
    )
    checks = list(db.scalars(
        select(AnswerCheck)
        .where(
            AnswerCheck.tenant_id == answer.tenant_id,
            AnswerCheck.installation_id == answer.installation_id,
            AnswerCheck.answer_id == answer.answer_id,
        )
        .order_by(AnswerCheck.created_at, AnswerCheck.id)
    ))

    detail = answer_summary(answer)
    detail.update(
        schema_version=answer.schema_version,
        profile=answer.profile,
        run_id=answer.run_id,
        query_id=answer.query_id,
        trace_id=answer.trace_id,
        bot_version=answer.bot_version,
        guard_reason=answer.guard_reason,
        input_tokens=answer.input_tokens,
        output_tokens=answer.output_tokens,
        retrieval={'result_count': answer.retrieval_result_count, 'scorer': answer.retrieval_scorer},
        received_at=utc_iso(answer.received_at),
        updated_at=utc_iso(answer.updated_at),
        conflict_event_ids=list(answer.conflict_event_ids or ()),
        content_erased_at=utc_iso(content_erased_at),
        sources=[_source_detail(source) for source in answer.sources],
        checks=[_check_detail(check, include_content and content_erased_at is None) for check in checks],
        check_status=checks[-1].status if checks else None,
        content=None,
    )
    detail['feedback']['history'] = [
        {
            'revision': row.revision,
            'action': row.action,
            'rating': row.rating,
            'reason_code': row.reason_code,
            'occurred_at': utc_iso(row.occurred_at),
            'received_at': utc_iso(row.received_at),
            'state': row.state,
        }
        for row in history
    ]

    if include_content:
        content = _answer_content(db, answer, datetime.now(timezone.utc)) if content_erased_at is None else {}
        logger.info(
            'answer content read token_id=%s tenant_id=%s installation_id=%s answer_id=%s kinds=%s',
            principal.token_id,
            answer.tenant_id,
            answer.installation_id,
            answer.answer_id,
            ','.join(sorted(content)) or '-',
        )
        detail['content'] = content
    return detail
