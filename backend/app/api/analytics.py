from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date, datetime, timezone
from typing import Literal

from anyio import CapacityLimiter, to_thread
from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import JSON, ColumnElement, func, null, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.api.events import error_response
from app.core.auth import Principal, require_scope
from app.core.config import settings
from app.core.db import get_db
from app.models.models import Answer, AnswerMetadata, EventInbox, FeedbackHistory, ProcessingJob
from app.services.access import (
    AnswerFilters,
    FilterRejected,
    answer_filter_clauses,
    answer_filter_params,
    effective_installation,
    erasure_requested,
    metadata_filter_clauses,
    production_answers,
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
    SUMMARY_COLUMNS,
    bucket_end,
    bucket_start,
    bucketed_report,
    count_where,
    grouped_report,
    period_start,
    period_start_column,
    report_block,
    summarize,
)
from app.worker import JOB_FAILED

router = APIRouter()

UNASSIGNED_FEEDBACK_STATES = ('pending', 'orphaned')
MAX_PARALLEL_SUMMARIES = 2

_summary_limiter = CapacityLimiter(MAX_PARALLEL_SUMMARIES)
_tenant_limiters: defaultdict[str, CapacityLimiter] = defaultdict(lambda: CapacityLimiter(1))


def _report_clauses(principal: Principal, installation_id: str, filters: AnswerFilters) -> list[ColumnElement[bool]]:
    return [
        *visible_answer_clauses(principal),
        *answer_filter_clauses(filters),
        *metadata_filter_clauses(filters),
        Answer.installation_id == installation_id,
        production_answers(),
    ]


def _start_snapshot(db: Session) -> None:
    if db.get_bind().dialect.name == 'postgresql':
        db.rollback()
        db.connection(execution_options={'isolation_level': 'REPEATABLE READ'})


def _json_values(db: Session, column: ColumnElement, *conditions: ColumnElement[bool]) -> ColumnElement:
    postgresql = db.get_bind().dialect.name == 'postgresql'
    values = func.jsonb_agg(column, type_=JSONB) if postgresql else func.json_group_array(column, type_=JSON)
    return select(values).where(*conditions).correlate(Answer).scalar_subquery()


def _population_disclosures(
    db: Session, principal: Principal, installation_id: str, metadata_key: str | None, min_group_size: int
) -> dict[str, PopulationDisclosure]:
    metadata: ColumnElement = null()
    if metadata_key is not None:
        metadata = _json_values(
            db, AnswerMetadata.value, AnswerMetadata.answer_ref == Answer.id, AnswerMetadata.key == metadata_key
        )
    members = (
        select(
            period_start_column(db, 'day').label('day'),
            Answer.bot_id,
            Answer.collection_scope,
            metadata.label('metadata_values'),
            *SUMMARY_COLUMNS,
        )
        .where(*_report_clauses(principal, installation_id, AnswerFilters()))
        .subquery()
    )
    region = (members.c.day, members.c.bot_id, members.c.collection_scope, members.c.metadata_values)
    counts = (count_where(matches(members.c)).label(name) for name, matches in POPULATIONS.items())
    rows: dict[str, Counter[PopulationRow]] = {name: Counter() for name in POPULATIONS}
    for entry in db.execute(select(*region, *counts).group_by(*region)):
        row = PopulationRow(
            day=period_start(entry.day).date(),
            bot=entry.bot_id,
            collections=frozenset(entry.collection_scope),
            metadata=(
                frozenset(value for value in entry.metadata_values if value is not None)
                if entry.metadata_values
                else None
            ),
        )
        for name, population in rows.items():
            count = getattr(entry, name)
            if count:
                population[row] += count
    disclosures: dict[str, PopulationDisclosure] = {}
    for name, population in rows.items():
        same = next((known for known in disclosures if rows[known] == population), None)
        disclosures[name] = (
            PopulationDisclosure(population, metadata_key, min_group_size) if same is None else disclosures[same]
        )
    return disclosures


def _has_too_many_group_values(
    db: Session, principal: Principal, installation_id: str, metadata_key: str
) -> bool:
    answers = select(Answer.id).where(*_report_clauses(principal, installation_id, AnswerFilters()))
    values = (
        select(AnswerMetadata.value)
        .where(
            AnswerMetadata.key == metadata_key,
            AnswerMetadata.value.is_not(None),
            AnswerMetadata.answer_ref.in_(answers),
        )
        .distinct()
        .limit(settings.max_group_values + 1)
        .subquery()
    )
    return db.scalar(select(func.count()).select_from(values)) > settings.max_group_values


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
        ~erasure_requested(FeedbackHistory),
    )
    if filters.from_ is not None:
        query = query.where(FeedbackHistory.occurred_at >= filters.from_)
    if filters.to is not None:
        query = query.where(FeedbackHistory.occurred_at < filters.to)
    counts = dict(db.execute(query.group_by(FeedbackHistory.state)).all())
    return {state: counts.get(state, 0) for state in UNASSIGNED_FEEDBACK_STATES}


def _failed_events(
    db: Session, principal: Principal, installation_id: str, filters: AnswerFilters
) -> int | None:
    if 'quality:admin' not in principal.scopes:
        return None
    query = (
        select(func.count())
        .select_from(ProcessingJob)
        .join(EventInbox, EventInbox.id == ProcessingJob.inbox_id)
        .where(
            ProcessingJob.status == JOB_FAILED,
            EventInbox.tenant_id == principal.tenant_id,
            EventInbox.installation_id == installation_id,
            EventInbox.payload['purpose'].as_string() == 'production',
            ~erasure_requested(EventInbox),
        )
    )
    if filters.from_ is not None:
        query = query.where(EventInbox.occurred_at >= filters.from_)
    if filters.to is not None:
        query = query.where(EventInbox.occurred_at < filters.to)
    return db.scalar(query)


def _summary_or_error(
    db: Session, principal: Principal, filters: AnswerFilters, granularity: str | None, group_by: str | None
) -> dict | Response:
    try:
        filters = validate_filters(principal, filters)
        if group_by == 'metadata' and filters.metadata_key is None:
            raise FilterRejected(422, 'metadata_key_required', 'group_by=metadata requires metadata_key')
        if group_by == 'collection' and filters.collection is not None:
            raise FilterRejected(422, 'group_by_conflict', 'group_by=collection cannot be combined with collection')
        installation_id = effective_installation(principal, filters)
        if installation_id is None:
            raise FilterRejected(422, 'installation_required', 'installation_id is required for this credential')
    except FilterRejected as exc:
        return error_response(exc.status_code, exc.code, exc.detail)

    as_of = datetime.now(timezone.utc)
    filters = _whole_days(filters)
    _start_snapshot(db)
    if group_by == 'metadata' and _has_too_many_group_values(db, principal, installation_id, filters.metadata_key):
        return error_response(
            422, 'too_many_group_values', f'metadata_key has more than {settings.max_group_values} distinct values'
        )
    clauses = _report_clauses(principal, installation_id, filters)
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
        **report_block(summarize(db, clauses)[None], hidden_populations(conditions), min_group_size),
        'granularity': granularity,
        'buckets': (
            bucketed_report(db, clauses, granularity, min_group_size, hidden_in_bucket) if granularity else None
        ),
        'group_by': group_by,
        'groups': (
            grouped_report(
                db,
                clauses,
                group_by,
                filters.metadata_key,
                min_group_size,
                lambda value: hidden_populations(_conditions(filters, group_by, value)),
            )
            if group_by
            else None
        ),
        'data_gaps': {
            'events_failed': _failed_events(db, principal, installation_id, filters),
            'feedback_unassigned': _unassigned_feedback(db, principal, installation_id, filters),
        },
    }


@router.get('/v1/analytics/summary')
async def analytics_summary(
    filters: AnswerFilters = Depends(answer_filter_params),
    granularity: Literal['day', 'week', 'month'] | None = Query(None),
    group_by: Literal['bot', 'collection', 'metadata'] | None = Query(None),
    principal: Principal = Depends(require_scope('analytics:read')),
    db: Session = Depends(get_db),
):
    async with _tenant_limiters[principal.tenant_id]:
        return await to_thread.run_sync(
            _summary_or_error, db, principal, filters, granularity, group_by, limiter=_summary_limiter
        )
