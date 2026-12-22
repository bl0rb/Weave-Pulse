import dataclasses
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.events import error_response
from app.core.auth import Principal, require_scope
from app.core.config import settings
from app.core.db import get_db
from app.models.models import Answer, FeedbackHistory
from app.services.access import (
    AnswerFilters,
    FilterRejected,
    answer_filter_clauses,
    answer_filter_params,
    effective_installation,
    matches_metadata,
    utc_iso,
    validate_filters,
    visible_answer_clauses,
)
from app.services.metrics import COMPLETENESS_UNKNOWN, bucketed_report, grouped_report, report_block

router = APIRouter()

UNASSIGNED_FEEDBACK_STATES = ('pending', 'orphaned')
FILTER_DIMENSIONS = {
    'period': ('from_', 'to'),
    'bot': ('bot_id',),
    'collection': ('collection',),
    'metadata': ('metadata_key', 'metadata_value'),
}


def _report_clauses(principal: Principal, installation_id: str, filters: AnswerFilters) -> list:
    return [
        *visible_answer_clauses(principal),
        *answer_filter_clauses(filters),
        Answer.installation_id == installation_id,
        Answer.purpose == 'production',
        Answer.is_benchmark.is_(False),
    ]


def _report_answers(db: Session, principal: Principal, installation_id: str, filters: AnswerFilters) -> list[Answer]:
    query = select(Answer).where(*_report_clauses(principal, installation_id, filters))
    if filters.metadata_key is not None:
        query = query.options(selectinload(Answer.sources))
    answers = list(db.scalars(query.order_by(Answer.occurred_at, Answer.id)))
    if filters.metadata_key is None:
        return answers
    return [
        answer for answer in answers if matches_metadata(answer.sources, filters.metadata_key, filters.metadata_value)
    ]


def _report_count(db: Session, principal: Principal, installation_id: str, filters: AnswerFilters) -> int:
    if filters.metadata_key is not None:
        return len(_report_answers(db, principal, installation_id, filters))
    return db.scalar(select(func.count(Answer.id)).where(*_report_clauses(principal, installation_id, filters)))


def relaxed_filters(filters: AnswerFilters) -> list[AnswerFilters]:
    active = [
        dimension
        for dimension, fields in FILTER_DIMENSIONS.items()
        if any(getattr(filters, field) is not None for field in fields)
    ]
    variants = [[dimension] for dimension in active]
    if len(active) > 1:
        variants.append(active)
    return [
        dataclasses.replace(filters, **dict.fromkeys(field for name in names for field in FILTER_DIMENSIONS[name]))
        for names in variants
    ]


def small_complement(
    db: Session, principal: Principal, installation_id: str, filters: AnswerFilters, matched: int, min_group_size: int
) -> bool:
    for relaxed in relaxed_filters(filters):
        complement = _report_count(db, principal, installation_id, relaxed) - matched
        if 0 < complement < min_group_size:
            return True
    return False


def _unassigned_feedback(
    db: Session, principal: Principal, installation_id: str, filters: AnswerFilters
) -> dict[str, int | None]:
    if 'quality:admin' not in principal.scopes:
        return {state: None for state in UNASSIGNED_FEEDBACK_STATES}
    query = select(FeedbackHistory.state, func.count()).where(
        FeedbackHistory.tenant_id == principal.tenant_id,
        FeedbackHistory.installation_id == installation_id,
        FeedbackHistory.state.in_(UNASSIGNED_FEEDBACK_STATES),
        FeedbackHistory.purpose == 'production',
    )
    if filters.from_ is not None:
        query = query.where(FeedbackHistory.occurred_at >= filters.from_)
    if filters.to is not None:
        query = query.where(FeedbackHistory.occurred_at < filters.to)
    counts = dict(db.execute(query.group_by(FeedbackHistory.state)).all())
    return {state: counts.get(state, 0) for state in UNASSIGNED_FEEDBACK_STATES}


@router.get('/v1/analytics/summary')
def analytics_summary(
    filters: AnswerFilters = Depends(answer_filter_params),
    granularity: Literal['day', 'week', 'month'] | None = Query(None),
    group_by: Literal['bot', 'collection', 'metadata'] | None = Query(None),
    principal: Principal = Depends(require_scope('analytics:read')),
    db: Session = Depends(get_db),
):
    try:
        validate_filters(principal, filters)
        if group_by == 'metadata' and filters.metadata_key is None:
            raise FilterRejected(422, 'metadata_key_required', 'group_by=metadata requires metadata_key')
        installation_id = effective_installation(principal, filters)
        if installation_id is None:
            raise FilterRejected(422, 'installation_required', 'installation_id is required for this credential')
    except FilterRejected as exc:
        return error_response(exc.status_code, exc.code, exc.detail)

    as_of = datetime.now(timezone.utc)
    answers = _report_answers(db, principal, installation_id, filters)
    min_group_size = settings.min_group_size
    hide_all = small_complement(db, principal, installation_id, filters, len(answers), min_group_size)
    return {
        'tenant_id': principal.tenant_id,
        'installation_id': installation_id,
        'from': utc_iso(filters.from_),
        'to': utc_iso(filters.to),
        'filters': {
            'bot_id': filters.bot_id,
            'collection': filters.collection,
            'metadata_key': filters.metadata_key,
            'metadata_value': filters.metadata_value,
        },
        'as_of': utc_iso(as_of),
        'completeness': COMPLETENESS_UNKNOWN,
        'min_group_size': min_group_size,
        **report_block(answers, min_group_size, hide_all=hide_all),
        'granularity': granularity,
        'buckets': bucketed_report(answers, granularity, min_group_size, hide_all=hide_all) if granularity else None,
        'group_by': group_by,
        'groups': (
            grouped_report(answers, group_by, filters.metadata_key, min_group_size, hide_all=hide_all)
            if group_by
            else None
        ),
        'data_gaps': {'feedback_unassigned': _unassigned_feedback(db, principal, installation_id, filters)},
    }
