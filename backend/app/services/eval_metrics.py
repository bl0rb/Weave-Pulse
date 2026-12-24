import math
from collections.abc import Iterable, Sequence
from statistics import median

DEFAULT_K_VALUES = (1, 3, 5, 10)
SCORE_EPSILON = 1e-9


def recall_key(k: int) -> str:
    return f'recall@{k}'


def score_keys(k_values: Iterable[int]) -> list[str]:
    return [recall_key(k) for k in k_values] + ['hit@1', 'mrr']


def _rank_order(hit: dict, position: int) -> tuple:
    rank = hit.get('rank')
    valid = isinstance(rank, int) and not isinstance(rank, bool)
    return (0 if valid else 1, rank if valid else 0, position)


def deduplicated_ids(hits: Sequence[dict]) -> tuple[list[str], bool]:
    ordered = [hit for _, hit in sorted(enumerate(hits), key=lambda item: _rank_order(item[1], item[0]))]
    ids: list[str] = []
    seen: set[str] = set()
    comparable = True
    for hit in ordered:
        key = hit.get('lineage_id')
        if not isinstance(key, str) or not key:
            comparable = False
            key = hit.get('document_id')
        if not isinstance(key, str) or not key or key in seen:
            continue
        seen.add(key)
        ids.append(key)
    return ids, comparable


def rank_scores(
    ids: Sequence[str],
    expected_ids: Sequence[str],
    k_values: Sequence[int],
    *,
    complete: bool,
    mrr_depth: int | None,
) -> dict[str, float]:
    expected = set(expected_ids)
    if not expected:
        return {}
    scores = {
        recall_key(k): len(expected.intersection(ids[:k])) / len(expected)
        for k in k_values
        if complete or len(ids) >= k
    }
    if complete or ids:
        scores['hit@1'] = 1.0 if ids and ids[0] in expected else 0.0
    if complete or len(ids) >= max(k_values):
        first_relevant = next((index for index, key in enumerate(ids[:mrr_depth], start=1) if key in expected), None)
        scores['mrr'] = 1.0 / first_relevant if first_relevant else 0.0
    return scores


def rank_metrics(
    hits: Sequence[dict], expected_ids: Sequence[str], k_values: Sequence[int], *, limit: int | None = None
) -> dict:
    ids, comparable = deduplicated_ids(hits)
    complete = limit is None or len(hits) < limit
    mrr_depth = None if complete else max(k_values)
    return {
        'comparable': comparable,
        'complete': complete,
        'ranked_ids': ids,
        **rank_scores(ids, expected_ids, k_values, complete=complete, mrr_depth=mrr_depth),
    }


def mean_value(values: Sequence[float]) -> dict:
    return {'value': sum(values) / len(values) if values else None, 'n': len(values)}


def percentile(values: Sequence[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(math.ceil(fraction * len(ordered)) - 1, 0)
    return ordered[index]


def latency_summary(values: Sequence[float]) -> dict:
    return {
        'median': median(values) if values else None,
        'p95': percentile(values, 0.95),
        'n': len(values),
    }


def summarize_results(results: Sequence, cases_by_id: dict, k_values: Sequence[int]) -> dict:
    keys = score_keys(k_values)
    measurements: dict[str, dict[str, list[float]]] = {name: {key: [] for key in keys} for name in ('chat', 'search')}
    comparable_counts = {'chat': 0, 'search': 0}
    outcome_matches: list[float] = []
    latencies: dict[str, list[float]] = {'search': [], 'chat': []}
    completed = 0
    for result in results:
        case = cases_by_id[result.case_id]
        if result.status == 'completed':
            completed += 1
        if result.outcome_matched is not None:
            outcome_matches.append(1.0 if result.outcome_matched else 0.0)
        if result.search_latency_ms is not None:
            latencies['search'].append(result.search_latency_ms)
        if result.chat_latency_ms is not None:
            latencies['chat'].append(result.chat_latency_ms)
        for measurement in ('chat', 'search'):
            metrics = (result.metrics or {}).get(measurement)
            if not metrics or not metrics.get('comparable') or not case.expected_lineage_ids:
                continue
            comparable_counts[measurement] += 1
            for key in keys:
                if key in metrics:
                    measurements[measurement][key].append(metrics[key])
    total = len(cases_by_id)
    return {
        'cases': total,
        'completed': completed,
        'errors': len(results) - completed,
        'coverage': completed / total if total else None,
        'outcome_accuracy': mean_value(outcome_matches),
        'chat': {
            **{key: mean_value(values) for key, values in measurements['chat'].items()},
            'comparable_cases': comparable_counts['chat'],
        },
        'search': {
            **{key: mean_value(values) for key, values in measurements['search'].items()},
            'comparable_cases': comparable_counts['search'],
        },
        'latency_ms': {name: latency_summary(values) for name, values in latencies.items()},
    }


def summarize_versions(results: Sequence) -> dict:
    collected: dict[str, set] = {}
    for result in results:
        for key, value in (result.versions or {}).items():
            if value is None:
                continue
            collected.setdefault(key, set()).add(value if isinstance(value, (str, int, float, bool)) else str(value))
    return {key: sorted(values, key=str) for key, values in sorted(collected.items())}
