import math
from collections.abc import Callable, Mapping, Sequence, Set
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import ColumnElement, FromClause, Integer, and_, cast, func, select, true
from sqlalchemy.orm import Session, aliased

from app.models.models import Answer, AnswerCollection, AnswerMetadata
from app.services.access import as_utc, utc_iso

GRANULARITIES = ('day', 'week', 'month')
KNOWN_RATINGS = ('helpful', 'wrong', 'outdated')
POSITIVE_RATINGS = ('helpful',)
RATABLE_CHANNELS = ('chat', 'chat_stream')
COMPLETENESS_UNKNOWN = 'unknown'


def rate(numerator: int, denominator: int) -> dict[str, Any]:
    return {'value': numerator / denominator if denominator else None, 'n': denominator}


def has_known_usage(answer: Any) -> ColumnElement[bool]:
    return and_(answer.status == 'completed', answer.input_tokens.is_not(None), answer.output_tokens.is_not(None))


POPULATIONS: dict[str, Callable[[Any], ColumnElement[bool]]] = {
    'requests': lambda answer: true(),
    'completed': lambda answer: answer.status == 'completed',
    'citation_known': lambda answer: and_(
        answer.status == 'completed', answer.outcome == 'answered', answer.citation_known.is_(True)
    ),
    'known_rating': lambda answer: answer.feedback_rating.in_(KNOWN_RATINGS),
    'ratable': lambda answer: and_(answer.status == 'completed', answer.channel.in_(RATABLE_CHANNELS)),
    'latency': lambda answer: and_(answer.status == 'completed', answer.duration_ms.is_not(None)),
    'ttft': lambda answer: and_(answer.status == 'completed', answer.ttft_ms.is_not(None)),
    'usage_known': has_known_usage,
}

DERIVED_POPULATIONS = {
    'requests': tuple(POPULATIONS),
    'completed': ('citation_known', 'ratable', 'latency', 'ttft', 'usage_known'),
}

COUNT_POPULATIONS = {
    'requests': 'requests',
    'completed': 'completed',
    'failed': 'completed',
    'cancelled': 'completed',
    'answered': 'completed',
    'citation_unknown': 'citation_known',
    'feedback_unknown_rating': 'known_rating',
    'token_usage_unknown': 'usage_known',
    'conflicts': 'requests',
}

CELL_POPULATIONS = {
    'clarify_rate': 'completed',
    'no_context_rate': 'completed',
    'citation_rate': 'citation_known',
    'positive_feedback_rate': 'known_rating',
    'feedback_coverage': 'ratable',
    'latency_ms': 'latency',
    'ttft_ms': 'ttft',
    'tokens': 'usage_known',
}


QUANTILE_CELLS = ('latency_ms', 'ttft_ms')
QUANTILE_SOURCES = {'latency_ms': ('latency', 'duration_ms'), 'ttft_ms': ('ttft', 'ttft_ms')}
SUMMARY_COLUMNS = (
    Answer.status,
    Answer.outcome,
    Answer.channel,
    Answer.citation_known,
    Answer.cited_source_count,
    Answer.feedback_rating,
    Answer.duration_ms,
    Answer.ttft_ms,
    Answer.input_tokens,
    Answer.output_tokens,
    Answer.conflict,
)


def count_where(condition: ColumnElement[bool]) -> ColumnElement[int]:
    return func.count().filter(condition)


def summary_counts(rows: FromClause) -> dict[str, ColumnElement]:
    columns = rows.c
    member = {name: matches(columns) for name, matches in POPULATIONS.items()}
    completed = member['completed']
    return {
        **{name: count_where(condition) for name, condition in member.items()},
        'failed': count_where(columns.status == 'failed'),
        'cancelled': count_where(columns.status == 'cancelled'),
        'answered': count_where(and_(completed, columns.outcome == 'answered')),
        'clarify': count_where(and_(completed, columns.outcome == 'clarify')),
        'no_context': count_where(and_(completed, columns.outcome == 'no_context')),
        'cited': count_where(and_(member['citation_known'], columns.cited_source_count > 0)),
        'rated': count_where(columns.feedback_rating.is_not(None)),
        'positive': count_where(columns.feedback_rating.in_(POSITIVE_RATINGS)),
        'ratable_rated': count_where(and_(member['ratable'], columns.feedback_rating.is_not(None))),
        'input_tokens': func.sum(columns.input_tokens).filter(member['usage_known']),
        'output_tokens': func.sum(columns.output_tokens).filter(member['usage_known']),
        'conflicts': count_where(columns.conflict.is_(True)),
    }


def distributions(db: Session, rows: FromClause, cell: str) -> dict[Any, dict[str, Any]]:
    population, column = QUANTILE_SOURCES[cell]
    value = rows.c[column]
    ranked = (
        select(
            rows.c.report_key,
            value.label('value'),
            func.row_number().over(partition_by=rows.c.report_key, order_by=value).label('position'),
            func.count().over(partition_by=rows.c.report_key).label('n'),
        )
        .where(POPULATIONS[population](rows.c))
        .subquery()
    )
    n, position = ranked.c.n, ranked.c.position
    positions = {'lower': (n + 1) // 2, 'upper': (n + 2) // 2, 'p95': (95 * n + 99) // 100}
    query = select(
        ranked.c.report_key,
        n,
        *(func.min(ranked.c.value).filter(position == rank).label(name) for name, rank in positions.items()),
    ).group_by(ranked.c.report_key, n)
    return {
        row.report_key: {
            'median': row.lower if row.n % 2 else (row.lower + row.upper) / 2,
            'p95': row.p95,
            'n': row.n,
        }
        for row in db.execute(query)
    }


def summarize(
    db: Session,
    clauses: Sequence[ColumnElement[bool]],
    report_key: ColumnElement | None = None,
    joined: tuple[Any, ColumnElement[bool]] | None = None,
) -> dict[Any, dict[str, Any]]:
    key = cast(None, Integer) if report_key is None else report_key
    query = select(key.label('report_key'), *SUMMARY_COLUMNS).where(*clauses)
    if joined is not None:
        query = query.join(*joined)
    rows = query.subquery()
    aggregate = select(*(expression.label(name) for name, expression in summary_counts(rows).items()))
    if report_key is not None:
        aggregate = aggregate.add_columns(rows.c.report_key).group_by(rows.c.report_key)
    quantiles = {cell: distributions(db, rows, cell) for cell in QUANTILE_CELLS}
    empty = {'median': None, 'p95': None, 'n': 0}
    summaries = {}
    for row in db.execute(aggregate).mappings():
        value = row.get('report_key')
        summaries[value] = {
            'requests': row['requests'],
            'completed': row['completed'],
            'failed': row['failed'],
            'cancelled': row['cancelled'],
            'answered': row['answered'],
            'clarify_rate': rate(row['clarify'], row['completed']),
            'no_context_rate': rate(row['no_context'], row['completed']),
            'citation_rate': rate(row['cited'], row['citation_known']),
            'citation_unknown': row['answered'] - row['citation_known'],
            'positive_feedback_rate': rate(row['positive'], row['known_rating']),
            'feedback_unknown_rating': row['rated'] - row['known_rating'],
            'feedback_coverage': rate(row['ratable_rated'], row['ratable']),
            **{cell: dict(values.get(value, empty)) for cell, values in quantiles.items()},
            'tokens': {
                'input_tokens': None if row['input_tokens'] is None else int(row['input_tokens']),
                'output_tokens': None if row['output_tokens'] is None else int(row['output_tokens']),
                'n': row['usage_known'],
            },
            'token_usage_unknown': row['completed'] - row['usage_known'],
            'conflicts': row['conflicts'],
        }
    return summaries


def protect_quantiles(cell: dict[str, Any], min_group_size: int) -> dict[str, Any]:
    n = cell['n']
    if n == 0:
        return cell
    answers_beyond = {'median': (n + 1) // 2, 'p95': n - math.ceil(0.95 * n) + 1}
    result: dict[str, Any] = {}
    for key, value in cell.items():
        if answers_beyond.get(key, min_group_size) < min_group_size:
            result.update({key: None, f'{key}_suppressed': True})
        else:
            result[key] = value
    return result


def report_block(summary: Mapping[str, Any], hidden_populations: Set[str], min_group_size: int) -> dict[str, Any]:
    hidden = set(hidden_populations)
    for population, derived in DERIVED_POPULATIONS.items():
        if population in hidden:
            hidden.update(derived)
    result: dict[str, Any] = {}
    for key, value in summary.items():
        if key in COUNT_POPULATIONS:
            result[key] = None if COUNT_POPULATIONS[key] in hidden else value
        elif CELL_POPULATIONS[key] in hidden:
            result[key] = {**{field: None for field in value}, 'suppressed': True}
        else:
            result[key] = protect_quantiles(value, min_group_size) if key in QUANTILE_CELLS else value
    result['suppressed'] = 'requests' in hidden
    return result


def bucket_start(moment: datetime, granularity: str) -> datetime:
    day = as_utc(moment).replace(hour=0, minute=0, second=0, microsecond=0)
    if granularity == 'day':
        return day
    if granularity == 'week':
        return day - timedelta(days=day.weekday())
    if granularity == 'month':
        return day.replace(day=1)
    raise ValueError(f'unknown granularity {granularity}')


def bucket_end(start: datetime, granularity: str) -> datetime:
    if granularity == 'day':
        return start + timedelta(days=1)
    if granularity == 'week':
        return start + timedelta(days=7)
    if granularity == 'month':
        if start.month == 12:
            return start.replace(year=start.year + 1, month=1)
        return start.replace(month=start.month + 1)
    raise ValueError(f'unknown granularity {granularity}')


def period_start_column(db: Session, granularity: str) -> ColumnElement:
    if granularity not in GRANULARITIES:
        raise ValueError(f'unknown granularity {granularity}')
    if db.get_bind().dialect.name == 'postgresql':
        return func.date_trunc(granularity, func.timezone('UTC', Answer.occurred_at))
    modifiers = {'day': (), 'week': ('weekday 0', '-6 days'), 'month': ('start of month',)}
    return func.date(Answer.occurred_at, *modifiers[granularity])


def period_start(value: datetime | str) -> datetime:
    moment = datetime.fromisoformat(value) if isinstance(value, str) else value
    return moment.replace(tzinfo=timezone.utc)


def bucketed_report(
    db: Session,
    clauses: Sequence[ColumnElement[bool]],
    granularity: str,
    min_group_size: int,
    hidden_populations: Callable[[datetime, datetime], Set[str]],
) -> list[dict[str, Any]]:
    summaries = {
        period_start(value): summary
        for value, summary in summarize(db, clauses, period_start_column(db, granularity)).items()
    }
    report = []
    for start in sorted(summaries):
        end = bucket_end(start, granularity)
        block = report_block(summaries[start], hidden_populations(start, end), min_group_size)
        report.append({'period_start': utc_iso(start), 'period_end': utc_iso(end), **block})
    return report


def group_source(
    group_by: str, metadata_key: str | None
) -> tuple[ColumnElement, tuple[Any, ColumnElement[bool]] | None]:
    if group_by == 'bot':
        return Answer.bot_id, None
    if group_by == 'collection':
        collections = aliased(AnswerCollection)
        return collections.collection, (collections, collections.answer_ref == Answer.id)
    if group_by == 'metadata':
        entries = aliased(AnswerMetadata)
        return entries.value, (
            entries,
            and_(entries.answer_ref == Answer.id, entries.key == metadata_key, entries.value.is_not(None)),
        )
    raise ValueError(f'unknown group_by {group_by}')


def grouped_report(
    db: Session,
    clauses: Sequence[ColumnElement[bool]],
    group_by: str,
    metadata_key: str | None,
    min_group_size: int,
    hidden_populations: Callable[[str], Set[str]],
) -> list[dict[str, Any]]:
    summaries = summarize(db, clauses, *group_source(group_by, metadata_key))
    return [
        {'value': value, **report_block(summaries[value], hidden_populations(value), min_group_size)}
        for value in sorted(summaries)
    ]
