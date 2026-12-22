from collections.abc import Sequence

from app.services.eval_metrics import SCORE_EPSILON, score_keys

MEASUREMENTS = ('chat', 'search')
TRACKED_VERSIONS = ('bot_version',)
DEFAULT_MIN_COVERAGE = 0.8

PASS = 'pass'
REGRESSION = 'regression'
INCONCLUSIVE = 'inconclusive'

CASE_REGRESSED = 'regressed'
CASE_INCOMPLETE = 'incomplete'
CASE_IMPROVED = 'improved'
CASE_UNCHANGED = 'unchanged'


def _measurement(result, name: str) -> dict | None:
    metrics = (result.metrics or {}).get(name)
    return metrics or None


def _comparable_pair(baseline, candidate, name: str) -> tuple[dict, dict] | None:
    before, after = _measurement(baseline, name), _measurement(candidate, name)
    if before is None or after is None or not (before.get('comparable') and after.get('comparable')):
        return None
    return before, after


def unmeasured(result) -> bool:
    return result.status == 'error' and not result.metrics and result.outcome is None


def call_failed(result, call: str) -> bool:
    return result.status == 'error' and any(
        part.startswith(f'{call}:') for part in (result.error or '').split(',')
    )


def _source_changes(before: dict, after: dict) -> dict | None:
    before_ids, after_ids = before.get('ranked_ids') or [], after.get('ranked_ids') or []
    if before_ids == after_ids:
        return None
    return {
        'added': [key for key in after_ids if key not in before_ids],
        'removed': [key for key in before_ids if key not in after_ids],
        'baseline': before_ids,
        'candidate': after_ids,
    }


def _version_changes(baseline, candidate) -> dict:
    changes = {}
    for key in TRACKED_VERSIONS:
        before, after = (baseline.versions or {}).get(key), (candidate.versions or {}).get(key)
        changes[key] = {
            'baseline': before,
            'candidate': after,
            'changed': None if before is None or after is None else before != after,
        }
    return changes


def _version_change_counts(cases: Sequence[dict]) -> dict:
    counts = {}
    for key in TRACKED_VERSIONS:
        states = [entry['version_changes'][key]['changed'] for entry in cases]
        counts[key] = {
            'changed': sum(1 for state in states if state is True),
            'unchanged': sum(1 for state in states if state is False),
            'unknown': sum(1 for state in states if state is None),
        }
    return counts


def compare_case(case, baseline, candidate, k_values: Sequence[int]) -> dict:
    keys = score_keys(k_values)
    changes: list[dict] = []
    missing: list[str] = []
    not_compared: list[str] = []
    sources_changed: dict = {}
    regressed = improved = False

    if case.expected_outcome:
        before, after = baseline.outcome_matched, candidate.outcome_matched
        if before is None or after is None:
            missing.append('outcome')
        elif before != after:
            changes.append(
                {'measurement': 'outcome', 'metric': 'outcome_matched', 'baseline': before, 'candidate': after}
            )
            regressed = regressed or before
            improved = improved or after

    for name in MEASUREMENTS:
        required = name == 'chat' and bool(case.expected_lineage_ids)
        pair = _comparable_pair(baseline, candidate, name)
        if pair is None:
            (missing if required else not_compared).append(name)
            continue
        before, after = pair
        changed = _source_changes(before, after)
        if changed:
            sources_changed[name] = changed
        if not case.expected_lineage_ids:
            continue
        for key in keys:
            old, new = before.get(key), after.get(key)
            if old is None or new is None:
                continue
            if new < old - SCORE_EPSILON:
                regressed = True
            elif new > old + SCORE_EPSILON:
                improved = True
            else:
                continue
            changes.append({'measurement': name, 'metric': key, 'baseline': old, 'candidate': new})

    if 'chat' not in missing and (call_failed(baseline, 'chat') or call_failed(candidate, 'chat')):
        missing.append('chat')
        if 'chat' in not_compared:
            not_compared.remove('chat')

    if regressed:
        status = CASE_REGRESSED
    elif missing:
        status = CASE_INCOMPLETE
    elif improved:
        status = CASE_IMPROVED
    else:
        status = CASE_UNCHANGED
    return {
        'query_id': case.query_id,
        'status': status,
        'labels': dict(case.labels or {}),
        'outcome': {
            'expected': case.expected_outcome,
            'baseline': baseline.outcome,
            'candidate': candidate.outcome,
        },
        'changes': changes,
        'missing': missing,
        'not_compared': not_compared,
        'sources_changed': sources_changed,
        'version_changes': _version_changes(baseline, candidate),
    }


def _metric_deltas(pairs: list[tuple], k_values: Sequence[int]) -> dict:
    deltas: dict = {}
    for name in MEASUREMENTS:
        values: dict[str, tuple[list[float], list[float]]] = {key: ([], []) for key in score_keys(k_values)}
        for case, baseline, candidate in pairs:
            if not case.expected_lineage_ids:
                continue
            pair = _comparable_pair(baseline, candidate, name)
            if pair is None:
                continue
            for key, (old_values, new_values) in values.items():
                if pair[0].get(key) is not None and pair[1].get(key) is not None:
                    old_values.append(pair[0][key])
                    new_values.append(pair[1][key])
        deltas[name] = {key: _delta(old, new) for key, (old, new) in values.items()}
    outcome_pairs = [
        (baseline.outcome_matched, candidate.outcome_matched)
        for case, baseline, candidate in pairs
        if case.expected_outcome and baseline.outcome_matched is not None and candidate.outcome_matched is not None
    ]
    deltas['outcome_accuracy'] = _delta(
        [1.0 if old else 0.0 for old, _ in outcome_pairs], [1.0 if new else 0.0 for _, new in outcome_pairs]
    )
    return deltas


def _delta(old: list[float], new: list[float]) -> dict:
    if not old:
        return {'baseline': None, 'candidate': None, 'delta': None, 'n': 0}
    before, after = sum(old) / len(old), sum(new) / len(new)
    return {'baseline': before, 'candidate': after, 'delta': after - before, 'n': len(old)}


def compare_runs(
    *,
    baseline_run,
    candidate_run,
    baseline_results: Sequence,
    candidate_results: Sequence,
    candidate_cases: Sequence,
    k_values: Sequence[int],
    min_coverage: float = DEFAULT_MIN_COVERAGE,
) -> dict:
    baseline_by_query = {result.query_id: result for result in baseline_results}
    candidate_by_case = {result.case_id: result for result in candidate_results}
    candidate_queries = {case.query_id for case in candidate_cases}
    excluded: list[dict] = []
    pairs: list[tuple] = []
    for case in candidate_cases:
        candidate = candidate_by_case.get(case.id)
        baseline = baseline_by_query.get(case.query_id)
        if candidate is None:
            excluded.append({'query_id': case.query_id, 'reason': 'not_measured'})
        elif baseline is None:
            excluded.append({'query_id': case.query_id, 'reason': 'not_in_baseline'})
        elif baseline.case_hash != candidate.case_hash:
            excluded.append({'query_id': case.query_id, 'reason': 'case_changed'})
        elif unmeasured(baseline) or unmeasured(candidate):
            excluded.append({'query_id': case.query_id, 'reason': 'measurement_error'})
        else:
            pairs.append((case, baseline, candidate))
    for query_id in sorted(set(baseline_by_query) - candidate_queries):
        excluded.append({'query_id': query_id, 'reason': 'not_in_candidate'})

    cases = [compare_case(case, baseline, candidate, k_values) for case, baseline, candidate in pairs]
    counts = {status: 0 for status in (CASE_REGRESSED, CASE_INCOMPLETE, CASE_IMPROVED, CASE_UNCHANGED)}
    for entry in cases:
        counts[entry['status']] += 1

    groups: dict[tuple[str, str], list[int]] = {}
    for index, (case, _, _) in enumerate(pairs):
        for key, value in sorted((case.labels or {}).items()):
            groups.setdefault((key, str(value)), []).append(index)
    group_entries = []
    for (key, value), indexes in sorted(groups.items()):
        group_pairs = [pairs[index] for index in indexes]
        group_entries.append({
            'label': key,
            'value': value,
            'cases': len(indexes),
            'regressed': sum(1 for index in indexes if cases[index]['status'] == CASE_REGRESSED),
            'incomplete': sum(1 for index in indexes if cases[index]['status'] == CASE_INCOMPLETE),
            'metrics': _metric_deltas(group_pairs, k_values),
        })

    total = len(candidate_cases)
    coverage = len(pairs) / total if total else 0.0
    if not pairs:
        result = INCONCLUSIVE
    elif counts[CASE_REGRESSED]:
        result = REGRESSION
    elif counts[CASE_INCOMPLETE] or coverage < min_coverage:
        result = INCONCLUSIVE
    else:
        result = PASS
    return {
        'run_id': str(candidate_run.id),
        'baseline_id': str(baseline_run.id),
        'result': result,
        'coverage': {'paired': len(pairs), 'cases': total, 'value': coverage, 'min_coverage': min_coverage},
        'summary': counts,
        'version_changes': _version_change_counts(cases),
        'excluded_cases': excluded,
        'metrics': _metric_deltas(pairs, k_values),
        'groups': group_entries,
        'cases': cases,
    }
