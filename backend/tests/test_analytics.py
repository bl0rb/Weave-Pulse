import asyncio
import threading
import time
import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from sqlalchemy import func, select

from app.api import analytics
from app.core.config import settings
from app.core.db import SessionLocal
from app.main import app
from app.models.models import Answer
from app.services.disclosure import PopulationDisclosure, PopulationRow
from app.services.metrics import (
    CELL_POPULATIONS,
    POPULATIONS,
    bucket_end,
    bucket_start,
)
from app.services.projection import mark_benchmark_answers, orphan_pending_feedback
from tests.conftest import (
    INSTALLATION,
    TENANT,
    client,
    drain_jobs,
    load_fixture,
    make_token,
    new_uuid,
    otlp_request,
    post_event,
    post_logs,
)

EXAMPLE_REPORT = {
    'completed': 2,
    'answered': 1,
    'clarify_rate': {'value': 0.5, 'n': 2},
    'citation_rate': {'value': 1.0, 'n': 1},
    'positive_feedback_rate': {'value': None, 'n': 0},
    'completeness': 'unknown',
}


def completed_event(
    *,
    answer_id: str | None = None,
    occurred_at: str = '2026-12-01T10:00:00Z',
    outcome: str = 'answered',
    cited: bool | None = True,
    collection_scope=('service',),
    bot_id: str = 'service-assistant',
    channel: str = 'chat_stream',
    metadata: dict | None = None,
    duration_ms: int | None = 1000,
    ttft_ms: int | None = 200,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    bot_version: str | None = None,
) -> dict:
    envelope = load_fixture('answer_completed')
    envelope.update(
        event_id=new_uuid(),
        answer_id=answer_id or new_uuid(),
        occurred_at=occurred_at,
        collection_scope=list(collection_scope),
    )
    data = envelope['data']
    data.update(outcome=outcome, bot_id=bot_id, channel=channel, duration_ms=duration_ms, ttft_ms=ttft_ms)
    data.update(input_tokens=input_tokens, output_tokens=output_tokens, bot_version=bot_version)
    source = data['sources'][0]
    source.update(cited=cited, collection=collection_scope[0] if collection_scope else None)
    if metadata is not None:
        source['metadata'] = metadata
    return envelope


def failed_event(*, answer_id: str | None = None, occurred_at: str = '2026-12-01T11:00:00Z') -> dict:
    envelope = load_fixture('answer_failed')
    envelope.update(event_id=new_uuid(), answer_id=answer_id or new_uuid(), occurred_at=occurred_at)
    return envelope


def feedback_event(answer_id: str, *, revision: int = 1, rating: str = 'helpful', occurred_at: str) -> dict:
    envelope = load_fixture('feedback_upserted')
    envelope.update(event_id=new_uuid(), answer_id=answer_id, occurred_at=occurred_at)
    envelope['data'] = {'revision': revision, 'rating': rating, 'reason_code': None}
    return envelope


def ingest(token: str, *envelopes: dict) -> None:
    for envelope in envelopes:
        response = post_event(client, token, envelope)
        assert response.status_code in (200, 202), response.text
    drain_jobs()


def reader(scopes=('analytics:read',), *, allowed_collections=('service',), installation_id=INSTALLATION) -> str:
    return make_token(scopes, installation_id=installation_id, allowed_collections=allowed_collections)


def summary(token: str, **params):
    return client.get('/v1/analytics/summary', params=params, headers={'Authorization': f'Bearer {token}'})


def summary_ok(token: str, **params) -> dict:
    response = summary(token, **params)
    assert response.status_code == 200, response.text
    return response.json()


def numbers(report: dict) -> dict:
    return {key: value for key, value in report.items() if key != 'as_of'}


@pytest.fixture
def no_suppression(monkeypatch):
    monkeypatch.setattr(settings, 'min_group_size', 1)


def test_example_report_is_reproduced(writer_token, no_suppression):
    ingest(
        writer_token,
        completed_event(outcome='answered', cited=True),
        completed_event(outcome='clarify', cited=None),
    )
    report = summary_ok(reader())
    assert {key: report[key] for key in EXAMPLE_REPORT} == EXAMPLE_REPORT
    assert report['requests'] == 2
    assert report['tenant_id'] == TENANT and report['installation_id'] == INSTALLATION
    assert report['suppressed'] is False
    datetime.fromisoformat(report['as_of'].replace('Z', '+00:00'))


def test_report_metric_definitions(writer_token, no_suppression):
    first, second, third = new_uuid(), new_uuid(), new_uuid()
    ingest(
        writer_token,
        completed_event(answer_id=first, outcome='answered', cited=True, duration_ms=100, ttft_ms=10),
        completed_event(answer_id=second, outcome='answered', cited=False, duration_ms=300, ttft_ms=None),
        completed_event(answer_id=third, outcome='no_context', channel='openai', duration_ms=200, ttft_ms=30),
        failed_event(),
        feedback_event(first, rating='helpful', occurred_at='2026-12-01T12:00:00Z'),
        feedback_event(second, rating='wrong', occurred_at='2026-12-01T12:00:00Z'),
        feedback_event(third, rating='outdated', occurred_at='2026-12-01T12:00:00Z'),
    )
    report = summary_ok(reader())
    assert (report['requests'], report['completed'], report['failed'], report['cancelled']) == (4, 3, 1, 0)
    assert report['answered'] == 2
    assert report['no_context_rate'] == {'value': 1 / 3, 'n': 3}
    assert report['citation_rate'] == {'value': 0.5, 'n': 2}
    assert report['positive_feedback_rate'] == {'value': 1 / 3, 'n': 3}
    assert report['feedback_coverage'] == {'value': 1.0, 'n': 2}
    assert report['feedback_unknown_rating'] == 0
    assert report['latency_ms'] == {'median': 200, 'p95': 300, 'n': 3}
    assert report['ttft_ms'] == {'median': 20.0, 'p95': 30, 'n': 2}


def test_unknown_citations_are_not_counted_as_uncited(writer_token, no_suppression):
    no_sources = completed_event(outcome='answered')
    no_sources['data']['sources'] = []
    ingest(
        writer_token,
        completed_event(outcome='answered', cited=True),
        completed_event(outcome='answered', cited=None),
        completed_event(outcome='answered', cited=None),
        no_sources,
    )
    report = summary_ok(reader())
    assert report['answered'] == 4
    assert report['citation_rate'] == {'value': 1.0, 'n': 1}
    assert report['citation_unknown'] == 3


def test_empty_denominators_are_null(writer_token, no_suppression):
    ingest(writer_token, failed_event())
    report = summary_ok(reader())
    assert (report['requests'], report['completed'], report['failed']) == (1, 0, 1)
    for key in ('clarify_rate', 'no_context_rate', 'citation_rate', 'positive_feedback_rate', 'feedback_coverage'):
        assert report[key] == {'value': None, 'n': 0}
    assert report['latency_ms'] == {'median': None, 'p95': None, 'n': 0}
    assert report['ttft_ms'] == {'median': None, 'p95': None, 'n': 0}


def test_empty_report_has_zero_counts_and_null_rates():
    report = summary_ok(reader())
    assert report['requests'] == 0 and report['completed'] == 0
    assert report['clarify_rate'] == {'value': None, 'n': 0}
    assert report['tokens'] == {'input_tokens': None, 'output_tokens': None, 'n': 0}
    assert report['token_usage_unknown'] == 0
    assert report['suppressed'] is False


def test_token_totals_cover_completed_production_answers_with_known_usage(writer_token, no_suppression):
    benchmark = completed_event(input_tokens=1000, output_tokens=1000)
    benchmark.update(purpose='benchmark', run_id='run-1', query_id='q1')
    flagged = new_uuid()
    ingest(
        writer_token,
        completed_event(input_tokens=120, output_tokens=30),
        completed_event(answer_id=flagged, input_tokens=500, output_tokens=500),
        completed_event(input_tokens=80, output_tokens=0, outcome='clarify'),
        completed_event(input_tokens=0, output_tokens=0, outcome='refused'),
        completed_event(),
        completed_event(input_tokens=40, output_tokens=None),
        failed_event(),
        benchmark,
    )
    with SessionLocal() as db:
        mark_benchmark_answers(db, TENANT, INSTALLATION, [uuid.UUID(flagged)])
        db.commit()
    report = summary_ok(reader())
    assert (report['requests'], report['completed'], report['failed']) == (6, 5, 1)
    assert report['tokens'] == {'input_tokens': 200, 'output_tokens': 30, 'n': 3}
    assert report['token_usage_unknown'] == 2


def test_completed_answers_without_usage_give_null_totals(writer_token, no_suppression):
    ingest(writer_token, completed_event(), completed_event(input_tokens=None, output_tokens=7))
    report = summary_ok(reader())
    assert report['tokens'] == {'input_tokens': None, 'output_tokens': None, 'n': 0}
    assert report['token_usage_unknown'] == 2


def test_token_totals_are_grouped_and_bucketed(writer_token, no_suppression):
    ingest(
        writer_token,
        completed_event(bot_id='bot-a', input_tokens=10, output_tokens=1, occurred_at='2026-12-01T10:00:00Z'),
        completed_event(bot_id='bot-a', input_tokens=20, output_tokens=2, occurred_at='2026-12-02T10:00:00Z'),
        completed_event(bot_id='bot-b', occurred_at='2026-12-02T11:00:00Z'),
    )
    groups = {group['value']: group for group in summary_ok(reader(), group_by='bot')['groups']}
    assert groups['bot-a']['tokens'] == {'input_tokens': 30, 'output_tokens': 3, 'n': 2}
    assert groups['bot-a']['token_usage_unknown'] == 0
    assert groups['bot-b']['tokens'] == {'input_tokens': None, 'output_tokens': None, 'n': 0}
    assert groups['bot-b']['token_usage_unknown'] == 1
    buckets = summary_ok(reader(), granularity='day')['buckets']
    assert [bucket['tokens'] for bucket in buckets] == [
        {'input_tokens': 10, 'output_tokens': 1, 'n': 1},
        {'input_tokens': 20, 'output_tokens': 2, 'n': 1},
    ]
    filtered = summary_ok(reader(), bot_id='bot-a')
    assert filtered['tokens'] == {'input_tokens': 30, 'output_tokens': 3, 'n': 2}


def test_benchmark_answers_and_duplicate_deliveries_do_not_change_numbers(writer_token, no_suppression):
    answered = completed_event(outcome='answered', cited=True)
    clarify = completed_event(outcome='clarify', cited=None)
    ingest(writer_token, answered, clarify)
    baseline = numbers(summary_ok(reader()))

    for envelope in (answered, clarify):
        response = post_event(client, writer_token, envelope)
        assert response.status_code == 200 and response.json()['status'] == 'duplicate'
    response = post_logs(client, writer_token, otlp_request([answered, clarify]))
    assert response.status_code == 200
    benchmark = load_fixture('benchmark_answer')
    benchmark.update(event_id=new_uuid(), answer_id=new_uuid(), occurred_at='2026-12-01T10:05:00Z')
    flagged_id = new_uuid()
    ingest(writer_token, benchmark, completed_event(answer_id=flagged_id, outcome='refused'))
    with SessionLocal() as db:
        assert mark_benchmark_answers(db, TENANT, INSTALLATION, [uuid.UUID(flagged_id)]) == 1
        db.commit()

    assert numbers(summary_ok(reader())) == baseline


def test_second_terminal_event_is_counted_once(writer_token, no_suppression):
    answer_id = new_uuid()
    ingest(writer_token, completed_event(answer_id=answer_id), failed_event(answer_id=answer_id))
    report = summary_ok(reader())
    assert (report['requests'], report['completed'], report['failed'], report['conflicts']) == (1, 1, 0, 1)


def test_unauthorized_collections_are_invisible_in_aggregates(writer_token, no_suppression):
    ingest(
        writer_token,
        completed_event(collection_scope=('service',)),
        completed_event(collection_scope=('service', 'hr'), outcome='clarify'),
        completed_event(collection_scope=('hr',), outcome='no_context'),
    )
    service_only = summary_ok(reader(allowed_collections=('service',)))
    assert (service_only['requests'], service_only['answered']) == (1, 1)
    assert service_only['clarify_rate'] == {'value': 0.0, 'n': 1}

    both = summary_ok(reader(allowed_collections=('service', 'hr')))
    assert both['requests'] == 3

    nothing = summary_ok(reader(allowed_collections=()))
    assert nothing['requests'] == 0

    filtered = summary_ok(reader(allowed_collections=('service',)), collection='hr')
    assert filtered['requests'] == 0

    grouped = summary_ok(reader(allowed_collections=('service',)), group_by='collection')
    assert [group['value'] for group in grouped['groups']] == ['service']


def test_answers_without_a_collection_count_for_tokens_with_the_none_right(writer_token, no_suppression):
    ingest(writer_token, completed_event(), completed_event(collection_scope=(), outcome='no_context'))
    report = summary_ok(reader(allowed_collections=('service', '__none__')), group_by='collection')
    assert report['requests'] == 2
    assert report['no_context_rate'] == {'value': 0.5, 'n': 2}
    assert [(group['value'], group['requests']) for group in report['groups']] == [('__none__', 1), ('service', 1)]
    assert summary_ok(reader(allowed_collections=('service',)))['requests'] == 1


def test_other_tenant_and_installation_are_invisible(writer_token, no_suppression):
    ingest(writer_token, completed_event())
    other_tenant = make_token(('analytics:read',), tenant_id='other', installation_id=INSTALLATION,
                              allowed_collections=('service',))
    assert summary_ok(other_tenant)['requests'] == 0
    other_installation = reader(installation_id='weave-eu-02')
    assert summary_ok(other_installation)['requests'] == 0
    response = summary(other_installation, installation_id=INSTALLATION)
    assert response.status_code == 403 and response.json()['code'] == 'installation_forbidden'


def test_tenant_wide_reader_must_name_installation(writer_token, no_suppression):
    ingest(writer_token, completed_event())
    token = reader(installation_id=None)
    response = summary(token)
    assert response.status_code == 422 and response.json()['code'] == 'installation_required'
    assert summary_ok(token, installation_id=INSTALLATION)['requests'] == 1


def test_scope_is_required():
    response = summary(reader(scopes=('answers:read',)))
    assert response.status_code == 403
    assert summary(make_token(('analytics:read',), expires_days=-1)).status_code == 401


def test_late_feedback_updates_the_answers_period(writer_token, no_suppression):
    answer_id = new_uuid()
    ingest(writer_token, completed_event(answer_id=answer_id, occurred_at='2026-12-01T10:00:00Z'))
    before = summary_ok(reader(), granularity='day')
    assert before['buckets'][0]['positive_feedback_rate'] == {'value': None, 'n': 0}

    ingest(writer_token, feedback_event(answer_id, rating='helpful', occurred_at='2026-12-03T09:00:00Z'))
    after = summary_ok(reader(), granularity='day')
    assert [bucket['period_start'] for bucket in after['buckets']] == ['2026-12-01T00:00:00Z']
    assert after['buckets'][0]['period_end'] == '2026-12-02T00:00:00Z'
    assert after['buckets'][0]['positive_feedback_rate'] == {'value': 1.0, 'n': 1}
    assert after['buckets'][0]['feedback_coverage'] == {'value': 1.0, 'n': 1}

    later_period = summary_ok(reader(), **{'from': '2026-12-03T00:00:00Z', 'to': '2026-12-04T00:00:00Z'})
    assert later_period['requests'] == 0
    assert later_period['positive_feedback_rate'] == {'value': None, 'n': 0}


def test_feedback_revision_changes_current_state(writer_token, no_suppression):
    answer_id = new_uuid()
    ingest(
        writer_token,
        completed_event(answer_id=answer_id),
        feedback_event(answer_id, revision=2, rating='wrong', occurred_at='2026-12-02T09:00:00Z'),
        feedback_event(answer_id, revision=1, rating='helpful', occurred_at='2026-12-02T08:00:00Z'),
    )
    assert summary_ok(reader())['positive_feedback_rate'] == {'value': 0.0, 'n': 1}


def test_erasure_removes_answer_from_its_period(writer_token, no_suppression):
    erased_id = new_uuid()
    ingest(writer_token, completed_event(answer_id=erased_id), completed_event(outcome='clarify'))
    assert summary_ok(reader())['requests'] == 2
    erasure = load_fixture('erasure_requested')
    erasure.update(event_id=new_uuid(), answer_id=erased_id, occurred_at='2026-12-05T10:00:00Z')
    erasure['data'] = {'scope': 'all'}
    ingest(writer_token, erasure)
    report = summary_ok(reader(), granularity='day')
    assert report['requests'] == 1 and report['answered'] == 0
    assert [bucket['period_start'] for bucket in report['buckets']] == ['2026-12-01T00:00:00Z']


def test_acknowledged_erasure_hides_the_answer_before_it_is_processed(writer_token, no_suppression):
    erased_id, orphan_id = new_uuid(), new_uuid()
    ingest(
        writer_token,
        completed_event(answer_id=erased_id),
        completed_event(outcome='clarify'),
        feedback_event(orphan_id, occurred_at='2026-12-01T12:00:00Z'),
    )
    for answer_id in (erased_id, orphan_id):
        erasure = load_fixture('erasure_requested')
        erasure.update(event_id=new_uuid(), answer_id=answer_id, occurred_at='2026-12-05T10:00:00Z')
        erasure['data'] = {'scope': 'all'}
        assert post_event(client, writer_token, erasure).status_code == 202
    report = summary_ok(reader(scopes=('analytics:read', 'quality:admin')), group_by='bot')
    assert (report['requests'], report['answered'], report['groups'][0]['requests']) == (1, 0, 1)
    assert report['data_gaps'] == {'events_failed': 0, 'feedback_unassigned': {'pending': 0, 'orphaned': 0}}


def test_time_range_and_granularity(writer_token, no_suppression):
    ingest(
        writer_token,
        completed_event(occurred_at='2026-11-30T23:59:59Z'),
        completed_event(occurred_at='2026-12-01T00:00:00Z'),
        completed_event(occurred_at='2026-12-07T12:00:00Z'),
        completed_event(occurred_at='2026-12-08T00:00:00Z'),
    )
    ranged = summary_ok(reader(), **{'from': '2026-12-01T00:00:00Z', 'to': '2026-12-08T00:00:00Z'})
    assert ranged['requests'] == 2
    assert ranged['from'] == '2026-12-01T00:00:00Z' and ranged['to'] == '2026-12-08T00:00:00Z'

    weekly = summary_ok(reader(), granularity='week')
    assert [(bucket['period_start'], bucket['requests']) for bucket in weekly['buckets']] == [
        ('2026-11-30T00:00:00Z', 2),
        ('2026-12-07T00:00:00Z', 2),
    ]
    monthly = summary_ok(reader(), granularity='month')
    assert [(bucket['period_start'], bucket['period_end'], bucket['requests']) for bucket in monthly['buckets']] == [
        ('2026-11-01T00:00:00Z', '2026-12-01T00:00:00Z', 1),
        ('2026-12-01T00:00:00Z', '2027-01-01T00:00:00Z', 3),
    ]
    assert summary_ok(reader())['buckets'] is None


def test_invalid_parameters_are_rejected():
    token = reader()
    response = summary(token, **{'from': '2026-12-02T00:00:00Z', 'to': '2026-12-01T00:00:00Z'})
    assert response.status_code == 422 and response.json()['code'] == 'invalid_range'
    response = summary(token, metadata_value='faq')
    assert response.status_code == 422 and response.json()['code'] == 'metadata_key_required'
    response = summary(token, group_by='metadata')
    assert response.status_code == 422 and response.json()['code'] == 'metadata_key_required'
    assert summary(token, granularity='year').status_code == 422


@pytest.mark.parametrize(
    'params',
    [
        {'from': '0001-01-01T00:00:00+02:00'},
        {'to': '9999-12-31T23:00:00-02:00'},
    ],
)
def test_times_that_do_not_exist_in_utc_are_rejected(params):
    response = summary(reader(), **params)
    assert (response.status_code, response.json()['code']) == (422, 'invalid_range')


@pytest.mark.parametrize('params', [{'from': '0001-01-01T00:00:00Z'}, {'to': '9999-12-31T23:59:59Z'}])
def test_first_and_last_representable_times_are_accepted(writer_token, no_suppression, params):
    ingest(writer_token, completed_event())
    for granularity in ('day', 'week', 'month'):
        assert summary_ok(reader(), granularity=granularity, **params)['buckets'][0]['requests'] == 1


def test_grouping_by_collection_with_a_collection_filter_is_rejected():
    response = summary(reader(), group_by='collection', collection='service')
    assert (response.status_code, response.json()['code']) == (422, 'group_by_conflict')
    assert summary(reader(), group_by='bot', collection='service').status_code == 200


def test_grouping_by_a_metadata_key_with_too_many_values_is_rejected(writer_token, no_suppression, monkeypatch):
    monkeypatch.setattr(settings, 'max_group_values', 2)
    benchmark = load_fixture('benchmark_answer')
    benchmark.update(event_id=new_uuid(), answer_id=new_uuid(), occurred_at='2026-12-01T10:05:00Z')
    benchmark['data']['sources'] = [
        {**completed_event()['data']['sources'][0], 'metadata': {'tier': 'only-in-benchmarks'}}
    ]
    ingest(
        writer_token,
        *(completed_event(metadata={'tier': tier}) for tier in ('a', 'b', 'b', [])),
        completed_event(metadata={'tier': 'not-visible'}, collection_scope=('hr',)),
        benchmark,
    )
    by_tier = {'metadata_key': 'tier', 'group_by': 'metadata'}
    assert [group['value'] for group in summary_ok(reader(), **by_tier)['groups']] == ['a', 'b']

    ingest(writer_token, completed_event(metadata={'tier': 'c'}))
    response = summary(reader(), **by_tier)
    assert (response.status_code, response.json()['code']) == (422, 'too_many_group_values')
    assert summary_ok(reader(), metadata_key='tier', metadata_value='c')['requests'] == 1
    assert summary_ok(reader(), metadata_key='tier', group_by='bot')['requests'] == 5


def test_small_groups_are_suppressed(writer_token):
    assert settings.min_group_size == 5
    answer_ids = [new_uuid() for _ in range(6)]
    ingest(
        writer_token,
        *(completed_event(answer_id=answer_id, bot_id='bot-a') for answer_id in answer_ids),
        completed_event(bot_id='bot-b'),
        completed_event(bot_id='bot-b', outcome='clarify'),
        feedback_event(answer_ids[0], rating='helpful', occurred_at='2026-12-01T12:00:00Z'),
    )
    report = summary_ok(reader(), group_by='bot')
    assert report['requests'] == 8 and report['suppressed'] is False
    assert report['positive_feedback_rate'] == {'value': None, 'n': None, 'suppressed': True}
    assert report['clarify_rate'] == {'value': 1 / 8, 'n': 8}

    bot_a, bot_b = report['groups']
    assert bot_a['value'] == 'bot-a' and bot_a['suppressed'] is True and bot_a['requests'] is None
    assert bot_a['citation_rate'] == {'value': None, 'n': None, 'suppressed': True}
    assert bot_b['value'] == 'bot-b' and bot_b['suppressed'] is True
    assert bot_b['requests'] is None and bot_b['completed'] is None and bot_b['answered'] is None
    assert bot_b['clarify_rate'] == {'value': None, 'n': None, 'suppressed': True}
    assert bot_b['latency_ms'] == {'median': None, 'p95': None, 'n': None, 'suppressed': True}
    assert bot_b['tokens'] == {'input_tokens': None, 'output_tokens': None, 'n': None, 'suppressed': True}
    assert bot_b['token_usage_unknown'] is None

    small = summary_ok(reader(), bot_id='bot-b')
    assert small['suppressed'] is True and small['requests'] is None
    complement_of_small = summary_ok(reader(), bot_id='bot-a')
    assert complement_of_small['suppressed'] is True and complement_of_small['requests'] is None


def test_suppressed_group_cannot_be_derived_from_the_total(writer_token):
    big = [new_uuid() for _ in range(6)]
    small = [new_uuid() for _ in range(2)]
    ingest(
        writer_token,
        *(completed_event(answer_id=answer_id, bot_id='big') for answer_id in big),
        *(completed_event(answer_id=answer_id, bot_id='small') for answer_id in small),
        *(feedback_event(answer_id, rating='helpful', occurred_at='2026-12-01T12:00:00Z') for answer_id in big),
        *(feedback_event(answer_id, rating='wrong', occurred_at='2026-12-01T12:00:00Z') for answer_id in small),
    )
    report = summary_ok(reader(), group_by='bot')
    assert report['positive_feedback_rate'] == {'value': 0.75, 'n': 8}
    assert all(group['suppressed'] for group in report['groups'])
    assert all(group['positive_feedback_rate']['suppressed'] for group in report['groups'])


def test_suppressed_bucket_cannot_be_derived_from_the_total(writer_token):
    ingest(
        writer_token,
        *(completed_event(occurred_at='2026-12-01T10:00:00Z') for _ in range(6)),
        *(completed_event(occurred_at='2026-12-02T10:00:00Z') for _ in range(2)),
    )
    report = summary_ok(reader(), granularity='day')
    assert report['requests'] == 8
    assert [bucket['suppressed'] for bucket in report['buckets']] == [True, True]

    window = summary_ok(reader(), **{'from': '2026-12-01T00:00:00Z', 'to': '2026-12-02T00:00:00Z'})
    assert window['suppressed'] is True and window['requests'] is None


def test_token_totals_with_few_known_usages_are_suppressed(writer_token):
    ingest(
        writer_token,
        *(completed_event(bot_id='big', input_tokens=10, output_tokens=5) for _ in range(6)),
        *(completed_event(bot_id='big') for _ in range(2)),
        *(completed_event(bot_id='small', input_tokens=7, output_tokens=3) for _ in range(2)),
        *(completed_event(bot_id='small') for _ in range(4)),
    )
    report = summary_ok(reader(), group_by='bot')
    assert report['requests'] == 14 and report['suppressed'] is False
    assert report['tokens'] == {'input_tokens': 74, 'output_tokens': 36, 'n': 8}
    assert report['token_usage_unknown'] == 6
    groups = {group['value']: group for group in report['groups']}
    assert groups['big']['suppressed'] is False and groups['small']['suppressed'] is False
    assert groups['big']['tokens'] == {'input_tokens': None, 'output_tokens': None, 'n': None, 'suppressed': True}
    assert groups['small']['tokens'] == {
        'input_tokens': None, 'output_tokens': None, 'n': None, 'suppressed': True,
    }
    assert groups['small']['clarify_rate'] == {'value': 0.0, 'n': 6}

    narrow = summary_ok(reader(), bot_id='small')
    assert narrow['suppressed'] is False and narrow['completed'] == 6
    assert narrow['tokens'] == {'input_tokens': None, 'output_tokens': None, 'n': None, 'suppressed': True}


def test_token_totals_cannot_be_derived_by_subtracting_filtered_reports(writer_token):
    hidden = {'input_tokens': None, 'output_tokens': None, 'n': None, 'suppressed': True}
    ingest(
        writer_token,
        *(
            completed_event(bot_id='bot-a', input_tokens=100, output_tokens=10, metadata={'tier': 'a'})
            for _ in range(10)
        ),
        *(completed_event(bot_id='bot-b', metadata={'tier': 'b'}) for _ in range(5)),
        completed_event(bot_id='bot-b', input_tokens=4321, output_tokens=432, metadata={'tier': 'b'}),
    )
    token = reader()
    total = summary_ok(token)
    assert total['tokens'] == {'input_tokens': 5321, 'output_tokens': 532, 'n': 11}

    narrow = summary_ok(token, bot_id='bot-a', granularity='day', group_by='bot')
    assert narrow['suppressed'] is False and narrow['requests'] == 10
    assert narrow['tokens'] == hidden
    assert narrow['clarify_rate'] == {'value': 0.0, 'n': 10}
    assert [bucket['tokens'] for bucket in narrow['buckets']] == [hidden]
    assert [group['tokens'] for group in narrow['groups']] == [hidden]
    assert summary_ok(token, bot_id='bot-b')['tokens'] == hidden
    assert summary_ok(token, metadata_key='tier', metadata_value='a')['tokens'] == hidden
    assert summary_ok(token, metadata_key='tier', bot_id='bot-a')['tokens'] == hidden

    ingest(
        writer_token,
        *(completed_event(bot_id='bot-b', input_tokens=1, output_tokens=1, metadata={'tier': 'b'}) for _ in range(4)),
    )
    widened = summary_ok(token, bot_id='bot-a', group_by='bot')
    assert widened['tokens'] == {'input_tokens': 1000, 'output_tokens': 100, 'n': 10}
    assert widened['groups'][0]['tokens'] == {'input_tokens': 1000, 'output_tokens': 100, 'n': 10}


def bot_failed(bot_id: str) -> dict:
    envelope = failed_event()
    envelope['data']['bot_id'] = bot_id
    return envelope


def rated(event: dict, rating: str) -> list[dict]:
    return [event, feedback_event(event['answer_id'], rating=rating, occurred_at='2026-12-01T12:00:00Z')]


def derive_rate(total: dict, narrow: dict) -> int:
    return round(total['value'] * total['n'] - narrow['value'] * narrow['n'])


def derive_p95(total: dict, narrow: dict) -> int | None:
    return total['p95'] if total['p95'] > narrow['p95'] else None


def derive_tokens(total: dict, narrow: dict) -> int:
    return total['input_tokens'] - narrow['input_tokens']


def is_hidden(cell: dict) -> bool:
    return cell['suppressed'] is True and all(value is None for key, value in cell.items() if key != 'suppressed')


DIFFERENCING_CELLS = {
    'clarify_rate': (
        lambda: [completed_event(bot_id='bot-b', outcome='clarify')], lambda: [bot_failed('bot-b')], derive_rate, 1,
    ),
    'no_context_rate': (
        lambda: [completed_event(bot_id='bot-b', outcome='no_context')], lambda: [bot_failed('bot-b')], derive_rate, 1,
    ),
    'citation_rate': (
        lambda: [completed_event(bot_id='bot-b', cited=False)],
        lambda: [completed_event(bot_id='bot-b', outcome='clarify')],
        derive_rate,
        0,
    ),
    'positive_feedback_rate': (
        lambda: rated(completed_event(bot_id='bot-b'), 'wrong'),
        lambda: [completed_event(bot_id='bot-b')],
        derive_rate,
        0,
    ),
    'feedback_coverage': (
        lambda: [completed_event(bot_id='bot-b')],
        lambda: [completed_event(bot_id='bot-b', channel='openai')],
        derive_rate,
        0,
    ),
    'latency_ms': (
        lambda: [completed_event(bot_id='bot-b', duration_ms=98765)],
        lambda: [completed_event(bot_id='bot-b', duration_ms=None)],
        derive_p95,
        98765,
    ),
    'ttft_ms': (
        lambda: [completed_event(bot_id='bot-b', ttft_ms=777)],
        lambda: [completed_event(bot_id='bot-b', ttft_ms=None)],
        derive_p95,
        777,
    ),
    'tokens': (
        lambda: [completed_event(bot_id='bot-b', input_tokens=4321, output_tokens=432)],
        lambda: [completed_event(bot_id='bot-b')],
        derive_tokens,
        4321,
    ),
}


@pytest.mark.parametrize('cell', sorted(DIFFERENCING_CELLS))
def test_single_answer_cannot_be_derived_by_relaxing_a_filter(writer_token, monkeypatch, cell):
    member, other, derive, single_value = DIFFERENCING_CELLS[cell]
    base = [completed_event(bot_id='bot-a', input_tokens=100, output_tokens=10) for _ in range(10)]
    ingest(
        writer_token,
        *base,
        *(feedback_event(event['answer_id'], occurred_at='2026-12-01T12:00:00Z') for event in base),
        *member(),
        *(event for _ in range(4) for event in other()),
    )
    token = reader()
    params = {'bot_id': 'bot-a', 'granularity': 'day', 'group_by': 'bot'}
    total = summary_ok(token)
    assert total['suppressed'] is False and total[cell]['n'] == 11

    monkeypatch.setattr(settings, 'min_group_size', 1)
    assert derive(summary_ok(token)[cell], summary_ok(token, **params)[cell]) == single_value

    monkeypatch.setattr(settings, 'min_group_size', 5)
    narrow = summary_ok(token, **params)
    assert narrow['suppressed'] is False and narrow['requests'] == 10
    assert is_hidden(narrow[cell])
    assert is_hidden(narrow['buckets'][0][cell]) and is_hidden(narrow['groups'][0][cell])

    ingest(writer_token, *(event for _ in range(4) for event in member()))
    widened = summary_ok(token, **params)
    assert widened[cell]['n'] == 10 and not widened[cell].get('suppressed')
    assert widened['buckets'][0][cell] == widened[cell] == widened['groups'][0][cell]
    assert summary_ok(token)[cell]['n'] == 15


def tier(value: str | None) -> dict:
    return {'document_type': 'faq'} if value is None else {'tier': value}


RELAXATIONS = {
    'collection': ({'collection': 'service'}, {'collection_scope': ('hr',)}),
    'metadata_value': ({'metadata_key': 'tier', 'metadata_value': 'a'}, {'metadata': tier('b')}),
    'metadata_key': ({'metadata_key': 'tier'}, {'metadata': tier(None)}),
    'from': ({'from': '2026-12-01T00:00:00Z'}, {'occurred_at': '2026-11-30T10:00:00Z'}),
    'to': ({'to': '2026-12-02T00:00:00Z'}, {'occurred_at': '2026-12-02T10:00:00Z'}),
    'period': (
        {'from': '2026-12-01T00:00:00Z', 'to': '2026-12-02T00:00:00Z'}, {'occurred_at': '2026-12-02T10:00:00Z'},
    ),
    'bot_and_collection': (
        {'bot_id': 'bot-a', 'collection': 'service'}, {'bot_id': 'bot-b', 'collection_scope': ('hr',)},
    ),
    'bot_and_metadata': (
        {'bot_id': 'bot-a', 'metadata_key': 'tier', 'metadata_value': 'a'}, {'bot_id': 'bot-b', 'metadata': tier('b')},
    ),
}


@pytest.mark.parametrize('relaxation', sorted(RELAXATIONS))
def test_every_relaxable_filter_is_checked_for_differencing(writer_token, relaxation):
    params, complement = RELAXATIONS[relaxation]
    shared = {'bot_id': 'bot-a', 'metadata': tier('a')}
    ingest(
        writer_token,
        *(completed_event(**shared) for _ in range(10)),
        *(completed_event(**{**shared, **complement}, duration_ms=None) for _ in range(4)),
        completed_event(**{**shared, **complement}, duration_ms=98765),
    )
    token = reader(allowed_collections=('service', 'hr'))
    assert summary_ok(token)['latency_ms']['n'] == 11
    narrow = summary_ok(token, **params)
    assert narrow['suppressed'] is False and narrow['requests'] == 10
    assert is_hidden(narrow['latency_ms'])
    assert narrow['clarify_rate'] == {'value': 0.0, 'n': 10}

    ingest(writer_token, *(completed_event(**{**shared, **complement}) for _ in range(4)))
    assert summary_ok(token, **params)['latency_ms']['n'] == 10


def test_combined_relaxation_protects_request_counts(writer_token):
    ingest(
        writer_token,
        *(completed_event(bot_id='bot-a') for _ in range(10)),
        completed_event(bot_id='bot-b', collection_scope=('hr',), duration_ms=None),
    )
    token = reader(allowed_collections=('service', 'hr'))
    narrow = summary_ok(token, bot_id='bot-a', collection='service')
    assert narrow['suppressed'] is True

    other = {'bot_id': 'bot-b', 'collection_scope': ('hr',), 'duration_ms': None}
    ingest(writer_token, *(completed_event(**other) for _ in range(4)))
    narrow = summary_ok(token, bot_id='bot-a', collection='service')
    assert narrow['suppressed'] is False and narrow['latency_ms'] == {
        'median': 1000, 'p95': None, 'p95_suppressed': True, 'n': 10,
    }


def test_population_definitions_match_the_reported_denominators(writer_token, no_suppression):
    events = [
        completed_event(metadata=tier('a')),
        completed_event(metadata=tier('a'), cited=None),
        completed_event(metadata=tier('a'), cited=False, channel='openai'),
        completed_event(metadata=tier('a'), outcome='clarify', duration_ms=None, ttft_ms=None),
        completed_event(metadata=tier('a'), outcome='no_context', input_tokens=5, output_tokens=None),
        completed_event(metadata=tier('a'), input_tokens=5, output_tokens=7),
        failed_event(),
    ]
    events += [
        feedback_event(events[0]['answer_id'], rating='helpful', occurred_at='2026-12-01T12:00:00Z'),
        feedback_event(events[2]['answer_id'], rating='wrong', occurred_at='2026-12-01T12:00:00Z'),
        feedback_event(events[6]['answer_id'], rating='outdated', occurred_at='2026-12-01T12:00:00Z'),
    ]
    ingest(writer_token, *events)
    with SessionLocal() as db:
        members = {
            name: db.scalar(select(func.count()).select_from(Answer).where(member(Answer)))
            for name, member in POPULATIONS.items()
        }
    reported = summary_ok(reader())
    assert members == {'requests': reported['requests']} | {
        population: reported[cell]['n'] for cell, population in CELL_POPULATIONS.items()
    }


def test_small_siblings_that_together_reach_the_minimum_keep_the_rest_visible(writer_token):
    ingest(
        writer_token,
        *(completed_event(bot_id='big') for _ in range(6)),
        *(completed_event(bot_id='small-1') for _ in range(3)),
        *(completed_event(bot_id='small-2') for _ in range(2)),
    )
    groups = {group['value']: group for group in summary_ok(reader(), group_by='bot')['groups']}
    assert groups['big']['suppressed'] is False and groups['big']['requests'] == 6
    assert groups['small-1']['suppressed'] is True and groups['small-2']['suppressed'] is True


def disclosure(answers_by_bot: dict[str, int], minimum: int = 5) -> PopulationDisclosure:
    rows = {PopulationRow(date(2026, 12, 1), bot, frozenset(), None): n for bot, n in answers_by_bot.items() if n}
    return PopulationDisclosure(rows, None, minimum)


@pytest.mark.parametrize(
    'answers_by_bot, hidden_bots',
    [
        ({'a': 10, 'b': 2, 'c': 6}, {'b', 'c'}),
        ({'a': 10, 'b': 2, 'c': 3}, {'b', 'c'}),
        ({'a': 3, 'b': 0}, {'a'}),
        ({'a': 10, 'b': 6}, set()),
    ],
)
def test_small_values_get_complementary_suppression(answers_by_bot, hidden_bots):
    population = disclosure(answers_by_bot)
    assert {bot for bot in answers_by_bot if population.is_hidden((('bot', bot),), None, None)} == hidden_bots


def test_metadata_filter_and_grouping(writer_token, no_suppression):
    ingest(
        writer_token,
        completed_event(metadata={'document_type': 'faq', 'tags': ['premium', 'billing']}),
        completed_event(metadata={'document_type': 'manual', 'tags': ['premium'], 'pages': 3}),
        completed_event(metadata={'language': 'de'}),
    )
    token = reader()
    assert summary_ok(token, metadata_key='document_type')['requests'] == 2
    assert summary_ok(token, metadata_key='document_type', metadata_value='faq')['requests'] == 1
    assert summary_ok(token, metadata_key='tags', metadata_value='premium')['requests'] == 2
    assert summary_ok(token, metadata_key='pages', metadata_value='3')['requests'] == 1
    grouped = summary_ok(token, metadata_key='tags', group_by='metadata')
    assert [(group['value'], group['requests']) for group in grouped['groups']] == [('billing', 1), ('premium', 2)]


def test_unassigned_feedback_is_shown_to_admins_only(writer_token, no_suppression):
    ingest(writer_token, feedback_event(new_uuid(), occurred_at='2026-12-01T12:00:00Z'))
    assert summary_ok(reader())['data_gaps'] == {
        'events_failed': None, 'feedback_unassigned': {'pending': None, 'orphaned': None},
    }
    admin = reader(scopes=('analytics:read', 'quality:admin'))
    assert summary_ok(admin)['data_gaps'] == {'events_failed': 0, 'feedback_unassigned': {'pending': 1, 'orphaned': 0}}


def test_unassigned_benchmark_feedback_is_not_a_production_data_gap(writer_token, no_suppression):
    benchmark = feedback_event(new_uuid(), occurred_at='2026-12-01T12:00:00Z')
    benchmark.update(purpose='benchmark', run_id='run-1', query_id='service-017')
    ingest(writer_token, benchmark, feedback_event(new_uuid(), occurred_at='2026-12-01T12:05:00Z'))
    admin = reader(scopes=('analytics:read', 'quality:admin'))
    assert summary_ok(admin)['data_gaps'] == {'events_failed': 0, 'feedback_unassigned': {'pending': 1, 'orphaned': 0}}

    later = datetime.now(timezone.utc) + timedelta(hours=settings.pending_feedback_ttl_hours, minutes=1)
    with SessionLocal() as db:
        assert orphan_pending_feedback(db, later) == 2
        db.commit()
    assert summary_ok(admin)['data_gaps'] == {'events_failed': 0, 'feedback_unassigned': {'pending': 0, 'orphaned': 1}}


def test_failed_events_are_counted_for_admins_only(writer_token, no_suppression, monkeypatch):
    erased_id = new_uuid()
    benchmark = completed_event()
    benchmark.update(purpose='benchmark', run_id='run-1', query_id='service-017')
    elsewhere = completed_event()
    elsewhere['installation_id'] = 'weave-eu-02'

    def broken(*args, **kwargs):
        raise RuntimeError('boom')

    with monkeypatch.context() as patched:
        patched.setattr('app.worker.project_inbox_event', broken)
        patched.setattr(settings, 'job_max_attempts', 1)
        ingest(
            writer_token,
            completed_event(),
            completed_event(occurred_at='2026-12-20T10:00:00Z'),
            completed_event(answer_id=erased_id),
            benchmark,
        )
        ingest(make_token(installation_id='weave-eu-02'), elsewhere)
    erasure = load_fixture('erasure_requested')
    erasure.update(event_id=new_uuid(), answer_id=erased_id, occurred_at='2026-12-05T10:00:00Z')
    erasure['data'] = {'scope': 'all'}
    ingest(writer_token, erasure)

    period = {'from': '2026-12-01T00:00:00Z', 'to': '2026-12-08T00:00:00Z'}
    assert summary_ok(reader(), **period)['data_gaps']['events_failed'] is None
    admin = reader(scopes=('analytics:read', 'quality:admin'))
    assert summary_ok(admin, **period)['data_gaps']['events_failed'] == 1


def test_bucket_boundaries():
    moment = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    assert bucket_start(moment, 'day') == datetime(2026, 12, 31, tzinfo=timezone.utc)
    assert bucket_start(moment, 'week') == datetime(2026, 12, 28, tzinfo=timezone.utc)
    month = bucket_start(moment, 'month')
    assert month == datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert bucket_end(month, 'month') == datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert bucket_start(datetime(2026, 12, 1, 5), 'day') == datetime(2026, 12, 1, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    'durations, expected',
    [
        ([None, 5], {'median': 5, 'p95': 5, 'n': 1}),
        ([7, 7, 9, 30], {'median': 8, 'p95': 30, 'n': 4}),
        (range(1, 21), {'median': 10.5, 'p95': 19, 'n': 20}),
        ([None], {'median': None, 'p95': None, 'n': 0}),
    ],
)
def test_latency_uses_median_and_nearest_rank_p95(writer_token, monkeypatch, durations, expected):
    monkeypatch.setattr(settings, 'min_group_size', 1)
    ingest(writer_token, *(completed_event(duration_ms=duration) for duration in durations))
    assert summary_ok(reader())['latency_ms'] == expected


def test_metadata_values_of_every_type_are_filtered_and_grouped(writer_token, monkeypatch):
    monkeypatch.setattr(settings, 'min_group_size', 1)
    several_sources = completed_event(metadata={'tier': ['b', 'a', 'b']})
    several_sources['data']['sources'].append({**several_sources['data']['sources'][0], 'metadata': {'tier': 'a'}})
    ingest(
        writer_token,
        several_sources,
        completed_event(metadata={'tier': 'a'}),
        completed_event(metadata={'tier': 2}),
        completed_event(metadata={'tier': 1.5}),
        completed_event(metadata={'tier': True}),
        completed_event(metadata={'tier': ''}),
        completed_event(metadata={'tier': []}),
        completed_event(metadata={'other': 'a'}),
        failed_event(),
    )
    report = summary_ok(reader(), metadata_key='tier', group_by='metadata')
    assert report['requests'] == 7
    groups = {group['value']: group['requests'] for group in report['groups']}
    assert groups == {'': 1, '1.5': 1, '2': 1, 'a': 2, 'b': 1, 'true': 1}
    for value, count in groups.items():
        assert summary_ok(reader(), metadata_key='tier', metadata_value=value)['requests'] == count
    assert summary_ok(reader(), metadata_key='tier', metadata_value='A')['requests'] == 0
    assert summary_ok(reader(), metadata_key='missing', group_by='metadata')['groups'] == []


@pytest.mark.parametrize('name', ['installation_id', 'bot_id', 'collection', 'metadata_key', 'metadata_value'])
def test_nul_characters_in_filters_are_rejected(name):
    params = {'metadata_key': 'tier', name: 'a\x00b'}
    response = summary(reader(installation_id=None), **{'installation_id': INSTALLATION, **params})
    assert (response.status_code, response.json()['code']) == (422, 'invalid_filter')


async def _get_summaries(tokens: list[str]) -> list[int]:
    transport = httpx.ASGITransport(app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url='http://testserver') as parallel:
        responses = await asyncio.gather(
            *(parallel.get('/v1/analytics/summary', headers={'Authorization': f'Bearer {token}'}) for token in tokens)
        )
    return [response.status_code for response in responses]


def test_parallel_summaries_are_computed_with_limited_concurrency(monkeypatch):
    lock = threading.Lock()
    active = Counter()
    peak = Counter()
    population_disclosures = analytics._population_disclosures

    def compute(db, principal, *args):
        with lock:
            active.update([principal.tenant_id, 'all'])
            peak.update({name: active[name] - peak[name] for name in active if active[name] > peak[name]})
        time.sleep(0.05)
        with lock:
            active.subtract([principal.tenant_id, 'all'])
        return population_disclosures(db, principal, *args)

    monkeypatch.setattr(analytics, '_population_disclosures', compute)
    tenants = ['tenant-a', 'tenant-b', 'tenant-c']
    tokens = [make_token(('analytics:read',), tenant_id=tenant) for tenant in tenants]
    assert asyncio.run(_get_summaries(tokens * 3)) == [200] * 9
    assert peak == {**dict.fromkeys(tenants, 1), 'all': analytics.MAX_PARALLEL_SUMMARIES}


def test_a_summary_does_not_wait_for_the_queue_of_another_tenant(monkeypatch):
    heavy_started = threading.Event()
    light_done = threading.Event()
    waited = []
    population_disclosures = analytics._population_disclosures

    def compute(db, principal, *args):
        if principal.tenant_id == 'heavy':
            heavy_started.set()
            waited.append(light_done.wait(2))
        else:
            light_done.set()
        return population_disclosures(db, principal, *args)

    async def get_light_after_heavy() -> list[int]:
        queued = asyncio.create_task(_get_summaries([heavy] * 4))
        await asyncio.to_thread(heavy_started.wait, 5)
        await asyncio.sleep(0.2)
        return await _get_summaries([light]) + await queued

    monkeypatch.setattr(analytics, '_population_disclosures', compute)
    heavy, light = (make_token(('analytics:read',), tenant_id=tenant) for tenant in ('heavy', 'light'))
    assert asyncio.run(get_light_after_heavy()) == [200] * 5
    assert waited == [True] * 4


def test_a_failed_summary_frees_its_slot(monkeypatch):
    population_disclosures = analytics._population_disclosures
    calls = iter(range(6))

    def compute(*args):
        if next(calls) < 3:
            raise RuntimeError('failed')
        return population_disclosures(*args)

    monkeypatch.setattr(analytics, '_population_disclosures', compute)
    assert sorted(asyncio.run(_get_summaries([make_token(('analytics:read',))] * 6))) == [200] * 3 + [500] * 3
