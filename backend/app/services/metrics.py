import math
import statistics
from collections import defaultdict
from collections.abc import Callable, Sequence, Set
from datetime import datetime, timedelta
from typing import Any

from app.models.models import Answer
from app.services.access import answer_metadata_values, as_utc, utc_iso

GRANULARITIES = ('day', 'week', 'month')
GROUP_BY_OPTIONS = ('bot', 'collection', 'metadata')
KNOWN_RATINGS = ('helpful', 'wrong', 'outdated')
POSITIVE_RATINGS = ('helpful',)
RATABLE_CHANNELS = ('chat', 'chat_stream')
COMPLETENESS_UNKNOWN = 'unknown'


def rate(numerator: int, denominator: int) -> dict[str, Any]:
    return {'value': numerator / denominator if denominator else None, 'n': denominator}


def nearest_rank(sorted_values: Sequence[float], quantile: float) -> float:
    index = max(math.ceil(quantile * len(sorted_values)), 1) - 1
    return sorted_values[index]


def distribution(values: Sequence[int | None]) -> dict[str, Any]:
    present = sorted(value for value in values if value is not None)
    if not present:
        return {'median': None, 'p95': None, 'n': 0}
    return {'median': statistics.median(present), 'p95': nearest_rank(present, 0.95), 'n': len(present)}


def has_known_usage(answer: Any) -> bool:
    return answer.status == 'completed' and answer.input_tokens is not None and answer.output_tokens is not None


POPULATIONS: dict[str, Callable[[Any], bool]] = {
    'requests': lambda answer: True,
    'completed': lambda answer: answer.status == 'completed',
    'citation_known': lambda answer: (
        answer.status == 'completed' and answer.outcome == 'answered' and bool(answer.citation_known)
    ),
    'known_rating': lambda answer: answer.feedback_rating in KNOWN_RATINGS,
    'ratable': lambda answer: answer.status == 'completed' and answer.channel in RATABLE_CHANNELS,
    'latency': lambda answer: answer.status == 'completed' and answer.duration_ms is not None,
    'ttft': lambda answer: answer.status == 'completed' and answer.ttft_ms is not None,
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


def token_totals(answers: Sequence[Answer]) -> dict[str, Any]:
    if not answers:
        return {'input_tokens': None, 'output_tokens': None, 'n': 0}
    return {
        'input_tokens': sum(answer.input_tokens for answer in answers),
        'output_tokens': sum(answer.output_tokens for answer in answers),
        'n': len(answers),
    }


def summarize(answers: Sequence[Answer]) -> dict[str, Any]:
    completed = [answer for answer in answers if answer.status == 'completed']
    answered = [answer for answer in completed if answer.outcome == 'answered']
    citation_known = [answer for answer in answered if answer.citation_known]
    rated = [answer for answer in answers if answer.feedback_rating is not None]
    known = [answer for answer in rated if answer.feedback_rating in KNOWN_RATINGS]
    ratable = [answer for answer in completed if answer.channel in RATABLE_CHANNELS]
    usage_known = [answer for answer in completed if has_known_usage(answer)]
    return {
        'requests': len(answers),
        'completed': len(completed),
        'failed': sum(1 for answer in answers if answer.status == 'failed'),
        'cancelled': sum(1 for answer in answers if answer.status == 'cancelled'),
        'answered': len(answered),
        'clarify_rate': rate(sum(1 for answer in completed if answer.outcome == 'clarify'), len(completed)),
        'no_context_rate': rate(sum(1 for answer in completed if answer.outcome == 'no_context'), len(completed)),
        'citation_rate': rate(
            sum(1 for answer in citation_known if answer.cited_source_count > 0), len(citation_known)
        ),
        'citation_unknown': len(answered) - len(citation_known),
        'positive_feedback_rate': rate(
            sum(1 for answer in known if answer.feedback_rating in POSITIVE_RATINGS), len(known)
        ),
        'feedback_unknown_rating': len(rated) - len(known),
        'feedback_coverage': rate(sum(1 for answer in ratable if answer.feedback_rating is not None), len(ratable)),
        'latency_ms': distribution([answer.duration_ms for answer in completed]),
        'ttft_ms': distribution([answer.ttft_ms for answer in completed]),
        'tokens': token_totals(usage_known),
        'token_usage_unknown': len(completed) - len(usage_known),
        'conflicts': sum(1 for answer in answers if answer.conflict),
    }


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


def report_block(answers: Sequence[Answer], hidden_populations: Set[str], min_group_size: int) -> dict[str, Any]:
    hidden = set(hidden_populations)
    for population, derived in DERIVED_POPULATIONS.items():
        if population in hidden:
            hidden.update(derived)
    result: dict[str, Any] = {}
    for key, value in summarize(answers).items():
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


def bucketed_report(
    answers: Sequence[Answer],
    granularity: str,
    min_group_size: int,
    hidden_populations: Callable[[datetime, datetime], Set[str]],
) -> list[dict[str, Any]]:
    buckets: dict[datetime, list[Answer]] = defaultdict(list)
    for answer in answers:
        buckets[bucket_start(answer.occurred_at, granularity)].append(answer)
    report = []
    for start in sorted(buckets):
        end = bucket_end(start, granularity)
        block = report_block(buckets[start], hidden_populations(start, end), min_group_size)
        report.append({'period_start': utc_iso(start), 'period_end': utc_iso(end), **block})
    return report


def group_values(answer: Answer, group_by: str, metadata_key: str | None) -> set[str]:
    if group_by == 'bot':
        return {answer.bot_id}
    if group_by == 'collection':
        return set(answer.collection_scope or ())
    if group_by == 'metadata':
        return answer_metadata_values(answer.sources, metadata_key) if metadata_key else set()
    raise ValueError(f'unknown group_by {group_by}')


def grouped_report(
    answers: Sequence[Answer],
    group_by: str,
    metadata_key: str | None,
    min_group_size: int,
    hidden_populations: Callable[[str], Set[str]],
) -> list[dict[str, Any]]:
    groups: dict[str, list[Answer]] = defaultdict(list)
    for answer in answers:
        for value in group_values(answer, group_by, metadata_key):
            groups[value].append(answer)
    return [
        {'value': value, **report_block(groups[value], hidden_populations(value), min_group_size)}
        for value in sorted(groups)
    ]
