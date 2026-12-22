from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import pytest

from app.services.eval_metrics import deduplicated_ids, latency_summary, rank_metrics
from app.services.weave_client import parse_retry_after


def _hit(rank, lineage_id=None, document_id=None):
    return {'rank': rank, 'lineage_id': lineage_id, 'document_id': document_id or f'doc-{lineage_id}'}


def test_lineage_dedup_keeps_first_occurrence_in_rank_order():
    hits = [_hit(4, 'c'), _hit(2, 'a'), _hit(1, 'a'), _hit(3, 'b'), _hit(5, 'b')]
    assert deduplicated_ids(hits) == (['a', 'b', 'c'], True)


def test_rank_metrics_on_deduplicated_list():
    hits = [_hit(1, 'a'), _hit(2, 'a'), _hit(3, 'b'), _hit(4, 'c')]
    metrics = rank_metrics(hits, ['a', 'c'], [1, 3, 5])
    assert metrics['recall@1'] == 0.5
    assert metrics['recall@3'] == 1.0
    assert metrics['recall@5'] == 1.0
    assert metrics['hit@1'] == 1.0
    assert metrics['mrr'] == 1.0
    assert metrics['comparable'] is True
    assert metrics['ranked_ids'] == ['a', 'b', 'c']


def test_duplicates_do_not_push_relevant_lineage_down():
    hits = [_hit(1, 'x'), _hit(2, 'x'), _hit(3, 'x'), _hit(4, 'c')]
    metrics = rank_metrics(hits, ['c'], [1, 2])
    assert metrics['recall@2'] == 1.0
    assert metrics['hit@1'] == 0.0
    assert metrics['mrr'] == 0.5


def test_mrr_uses_first_relevant_rank():
    metrics = rank_metrics([_hit(1, 'x'), _hit(2, 'y'), _hit(3, 'c'), _hit(4, 'd')], ['d', 'c'], [1, 3])
    assert metrics['mrr'] == pytest.approx(1 / 3)
    assert metrics['recall@3'] == 0.5
    assert metrics['hit@1'] == 0.0


def test_no_hit_gives_zero():
    metrics = rank_metrics([_hit(1, 'x'), _hit(2, 'y')], ['c'], [1, 3])
    assert metrics['mrr'] == 0.0
    assert metrics['hit@1'] == 0.0
    assert metrics['recall@1'] == 0.0
    assert metrics['recall@3'] == 0.0


def test_empty_hit_list_is_comparable_and_scores_zero():
    metrics = rank_metrics([], ['c'], [1])
    assert metrics == {'comparable': True, 'ranked_ids': [], 'recall@1': 0.0, 'hit@1': 0.0, 'mrr': 0.0}


def test_missing_lineage_falls_back_to_document_id_and_is_not_comparable():
    hits = [_hit(1, None, 'doc-9'), _hit(2, 'a'), _hit(3, None, 'doc-9')]
    metrics = rank_metrics(hits, ['a'], [1, 3])
    assert metrics['ranked_ids'] == ['doc-9', 'a']
    assert metrics['comparable'] is False
    assert metrics['mrr'] == 0.5


def test_case_without_expected_lineages_has_no_rank_scores():
    metrics = rank_metrics([_hit(1, 'a')], [], [1, 3])
    assert metrics == {'comparable': True, 'ranked_ids': ['a']}


def test_ranked_ids_are_cut_at_largest_k():
    hits = [_hit(rank, f'l{rank}') for rank in range(1, 8)]
    assert rank_metrics(hits, ['l1'], [1, 3])['ranked_ids'] == ['l1', 'l2', 'l3']


def test_latency_summary():
    assert latency_summary([]) == {'median': None, 'p95': None, 'n': 0}
    summary = latency_summary(list(range(1, 21)))
    assert summary == {'median': 10.5, 'p95': 19, 'n': 20}


def test_retry_after_seconds_and_http_date():
    now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    assert parse_retry_after('7') == 7.0
    assert parse_retry_after(format_datetime(now + timedelta(seconds=30), usegmt=True), now) == 30.0
    assert parse_retry_after(format_datetime(now - timedelta(seconds=30), usegmt=True), now) == 0.0
    assert parse_retry_after('soon') is None
    assert parse_retry_after(None) is None
