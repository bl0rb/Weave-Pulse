import math
import statistics
from collections import defaultdict
from collections.abc import Sequence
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

COUNT_KEYS = (
    'requests',
    'completed',
    'failed',
    'cancelled',
    'answered',
    'citation_unknown',
    'feedback_unknown_rating',
    'token_usage_unknown',
    'conflicts',
)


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


def has_known_usage(answer: Answer) -> bool:
    return answer.status == 'completed' and answer.input_tokens is not None and answer.output_tokens is not None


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


def _is_small(n: int | None, min_group_size: int) -> bool:
    return n is not None and 0 < n < min_group_size


def _cell_keys(block: dict[str, Any]) -> list[str]:
    return [key for key, value in block.items() if isinstance(value, dict) and 'n' in value]


def apply_min_group_size(
    block: dict[str, Any],
    min_group_size: int,
    *,
    hide_all: bool | None = None,
    hidden_cells: set[str] = frozenset(),
) -> dict[str, Any]:
    if hide_all is None:
        hide_all = _is_small(block['requests'], min_group_size)
    result: dict[str, Any] = {}
    for key, value in block.items():
        if key in COUNT_KEYS:
            result[key] = None if hide_all else value
        elif isinstance(value, dict) and 'n' in value and (
            hide_all or key in hidden_cells or _is_small(value['n'], min_group_size)
        ):
            result[key] = {**{field: None for field in value}, 'suppressed': True}
        else:
            result[key] = value
    result['suppressed'] = hide_all
    return result


def report_block(
    answers: Sequence[Answer],
    min_group_size: int,
    *,
    hide_all: bool = False,
    hidden_cells: set[str] = frozenset(),
) -> dict[str, Any]:
    return apply_min_group_size(
        summarize(answers), min_group_size, hide_all=True if hide_all else None, hidden_cells=hidden_cells
    )


def complete_suppression(suppressed: list[bool], sizes: list[int], min_group_size: int) -> list[bool]:
    result = list(suppressed)
    while True:
        hidden_total = sum(size for size, hidden in zip(sizes, result) if hidden)
        if hidden_total == 0 or hidden_total >= min_group_size:
            return result
        candidates = [index for index, hidden in enumerate(result) if not hidden and sizes[index] > 0]
        if not candidates:
            return result
        result[min(candidates, key=lambda index: sizes[index])] = True


def sibling_blocks(
    summaries: Sequence[dict[str, Any]],
    min_group_size: int,
    *,
    hide_all: bool = False,
    hidden_cells: set[str] = frozenset(),
) -> list[dict]:
    if hide_all:
        return [apply_min_group_size(block, min_group_size, hide_all=True) for block in summaries]
    hidden = complete_suppression(
        [_is_small(block['requests'], min_group_size) for block in summaries],
        [block['requests'] for block in summaries],
        min_group_size,
    )
    block_hidden_cells: list[set[str]] = [set(hidden_cells) for _ in summaries]
    for key in _cell_keys(summaries[0]) if summaries else []:
        sizes = [block[key]['n'] for block in summaries]
        primary = [hidden[index] or _is_small(size, min_group_size) for index, size in enumerate(sizes)]
        for index, cell_hidden in enumerate(complete_suppression(primary, sizes, min_group_size)):
            if cell_hidden:
                block_hidden_cells[index].add(key)
    return [
        apply_min_group_size(block, min_group_size, hide_all=hidden[index], hidden_cells=block_hidden_cells[index])
        for index, block in enumerate(summaries)
    ]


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
    *,
    hide_all: bool = False,
    hidden_cells: set[str] = frozenset(),
) -> list[dict[str, Any]]:
    buckets: dict[datetime, list[Answer]] = defaultdict(list)
    for answer in answers:
        buckets[bucket_start(answer.occurred_at, granularity)].append(answer)
    starts = sorted(buckets)
    blocks = sibling_blocks(
        [summarize(buckets[start]) for start in starts], min_group_size, hide_all=hide_all, hidden_cells=hidden_cells
    )
    return [
        {
            'period_start': utc_iso(start),
            'period_end': utc_iso(bucket_end(start, granularity)),
            **block,
        }
        for start, block in zip(starts, blocks)
    ]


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
    *,
    hide_all: bool = False,
    hidden_cells: set[str] = frozenset(),
) -> list[dict[str, Any]]:
    groups: dict[str, list[Answer]] = defaultdict(list)
    for answer in answers:
        for value in group_values(answer, group_by, metadata_key):
            groups[value].append(answer)
    values = sorted(groups)
    blocks = sibling_blocks(
        [summarize(groups[value]) for value in values], min_group_size, hide_all=hide_all, hidden_cells=hidden_cells
    )
    return [{'value': value, **block} for value, block in zip(values, blocks)]
