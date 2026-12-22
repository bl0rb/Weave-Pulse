import uuid
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.events import error_response
from app.core.auth import Principal, require_scope
from app.core.config import settings
from app.core.db import get_db
from app.models.models import Answer, AnswerSource, FeedbackHistory
from app.services.access import (
    AnswerFilters,
    FilterRejected,
    answer_filter_clauses,
    answer_filter_params,
    answer_metadata_values,
    as_utc,
    effective_installation,
    matches_metadata,
    utc_iso,
    validate_filters,
    visible_answer_clauses,
)
from app.services.disclosure import (
    BOT,
    COLLECTION,
    DIMENSIONS,
    METADATA_KEY,
    METADATA_VALUE,
    Condition,
    PopulationDisclosure,
    PopulationRow,
)
from app.services.metrics import (
    COMPLETENESS_UNKNOWN,
    POPULATIONS,
    bucket_end,
    bucket_start,
    bucketed_report,
    grouped_report,
    report_block,
)

router = APIRouter()

UNASSIGNED_FEEDBACK_STATES = ('pending', 'orphaned')
POPULATION_COLUMNS = (
    Answer.id,
    Answer.occurred_at,
    Answer.bot_id,
    Answer.collection_scope,
    Answer.channel,
    Answer.status,
    Answer.outcome,
    Answer.citation_known,
    Answer.feedback_rating,
    Answer.duration_ms,
    Answer.ttft_ms,
    Answer.input_tokens,
    Answer.output_tokens,
)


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


def _population_disclosures(
    db: Session, principal: Principal, installation_id: str, metadata_key: str | None, min_group_size: int
) -> dict[str, PopulationDisclosure]:
    base = _report_clauses(principal, installation_id, AnswerFilters())
    sources: dict[uuid.UUID, list] = defaultdict(list)
    if metadata_key is not None:
        query = select(AnswerSource.answer_ref, AnswerSource.source_metadata).join(AnswerSource.answer).where(*base)
        for source in db.execute(query):
            sources[source.answer_ref].append(source)
    rows: dict[str, Counter[PopulationRow]] = {name: Counter() for name in POPULATIONS}
    for answer in db.execute(select(*POPULATION_COLUMNS).where(*base)):
        has_key = matches_metadata(sources[answer.id], metadata_key, None) if metadata_key is not None else False
        row = PopulationRow(
            day=as_utc(answer.occurred_at).date(),
            bot=answer.bot_id,
            collections=frozenset(answer.collection_scope),
            metadata=frozenset(answer_metadata_values(sources[answer.id], metadata_key)) if has_key else None,
        )
        for name, member in POPULATIONS.items():
            if member(answer):
                rows[name][row] += 1
    return {name: PopulationDisclosure(counts, metadata_key, min_group_size) for name, counts in rows.items()}


def _conditions(
    filters: AnswerFilters, group_by: str | None = None, group_value: str | None = None
) -> tuple[Condition, ...]:
    group_dimension = {'metadata': METADATA_VALUE}.get(group_by, group_by)
    candidates = (
        (BOT, filters.bot_id),
        (COLLECTION, filters.collection),
        (METADATA_KEY, filters.metadata_key),
        (METADATA_VALUE, filters.metadata_value),
        (group_dimension, group_value),
    )
    conditions = {(dimension, value) for dimension, value in candidates if value is not None}
    return tuple(sorted(conditions, key=lambda condition: (DIMENSIONS.index(condition[0]), condition[1])))


def _whole_days(filters: AnswerFilters) -> AnswerFilters:
    start, end = filters.from_, filters.to
    if start is not None:
        start = bucket_start(start, 'day')
    if end is not None and end != bucket_start(end, 'day') and end.date() < date.max:
        end = bucket_end(bucket_start(end, 'day'), 'day')
    return replace(filters, from_=start, to=end)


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
    filters = _whole_days(filters)
    answers = _report_answers(db, principal, installation_id, filters)
    min_group_size = settings.min_group_size
    disclosures = _population_disclosures(db, principal, installation_id, filters.metadata_key, min_group_size)
    conditions = _conditions(filters)

    def hidden_populations(
        selection: tuple[Condition, ...], start: datetime | None = filters.from_, end: datetime | None = filters.to
    ) -> set[str]:
        first = start.date() if start is not None else None
        last = end.date() if end is not None else None
        return {name for name, population in disclosures.items() if population.is_hidden(selection, first, last)}

    def hidden_in_bucket(start: datetime, end: datetime) -> set[str]:
        return hidden_populations(
            conditions,
            start if filters.from_ is None else max(start, filters.from_),
            end if filters.to is None else min(end, filters.to),
        )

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
        **report_block(answers, hidden_populations(conditions), min_group_size),
        'granularity': granularity,
        'buckets': bucketed_report(answers, granularity, min_group_size, hidden_in_bucket) if granularity else None,
        'group_by': group_by,
        'groups': (
            grouped_report(
                answers,
                group_by,
                filters.metadata_key,
                min_group_size,
                lambda value: hidden_populations(_conditions(filters, group_by, value)),
            )
            if group_by
            else None
        ),
        'data_gaps': {'feedback_unassigned': _unassigned_feedback(db, principal, installation_id, filters)},
    }
