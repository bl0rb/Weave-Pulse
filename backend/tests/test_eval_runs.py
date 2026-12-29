import json
import threading
import time
import uuid

import httpx
import pytest
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import SessionLocal, engine
from app.models.models import (
    Answer,
    EvalResult,
    EvalRun,
    EvalRunCollection,
    EvalTarget,
    GoldenSet,
    GoldenSetCase,
)
from app.services import eval_runner
from app.services.eval_pagination import encode_cursor
from app.services.weave_client import PURPOSE_HEADER, chat_context
from app.services.eval_runner import (
    MAX_CASE_RETRIES,
    TargetState,
    load_target_state,
    process_next_eval_step,
    save_target_state,
    target_lock,
)
from tests.conftest import INSTALLATION, client, drain_jobs, load_fixture, make_token, new_uuid, post_event
from tests.test_postgres import pg_client, pg_sessions  # noqa: F401

TOKEN_ENV = 'PULSE_TEST_WEAVE_TOKEN'
WEAVE_TOKEN = 'weave-technical-token'
BOT = 'service-assistant'

CASES = [
    {'query_id': 'q1', 'question': 'Frage eins', 'expected_outcome': 'answered', 'expected_lineage_ids': ['line-1'],
     'labels': {'topic': 'lieferung'}},
    {'query_id': 'q2', 'question': 'Frage zwei', 'expected_outcome': 'answered', 'expected_lineage_ids': ['line-2'],
     'labels': {'topic': 'versand'}},
]


class FakeWeave:
    def __init__(self) -> None:
        self.chat_context: dict[str, list] = {}
        self.search_results: dict[str, list] = {}
        self.outcomes: dict[str, str | None] = {}
        self.answer_ids: dict[str, str] = {}
        self.overrides: dict[tuple[str, str], httpx.Response] = {}
        self.scripted: list[httpx.Response] = []
        self.requests: list[tuple[str, dict, dict]] = []
        self.search_lineage = True
        self.chunks_per_lineage = 3
        self.collection = 'service'
        self.without_retrieval: set[str] = set()
        self.errors: list[Exception] = []
        self.purpose: str | None = 'benchmark'
        self.unmarked_questions: set[str] = set()
        self.chat_failures: list[httpx.Response] = []
        self.bot_version: str | None = 'cfg-00000000000000a1'
        self.bot_versions: dict[str, str | None] = {}
        self.search_trace: dict[str, dict] = {}
        self.chat_search_trace: dict[str, dict] = {}

    def set_case(self, question: str, lineages: list, *, outcome: str | None = 'answered') -> None:
        self.chat_context[question] = lineages
        self.search_results[question] = lineages
        self.outcomes[question] = outcome

    def handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append((request.url.path, dict(request.headers), body))
        if self.errors:
            error = self.errors.pop(0)
            if error is not None:
                raise error
        if self.scripted:
            return self.scripted.pop(0)
        if request.url.path == '/v1/chat' and self.chat_failures:
            return self.chat_failures.pop(0)
        question = body.get('query') or body.get('message')
        override = self.overrides.get((request.url.path, question))
        if override is not None:
            return override
        headers = self.purpose_headers(question)
        if request.url.path == '/v1/search':
            return httpx.Response(200, json=self._search(question, body), headers=headers)
        if request.url.path == '/v1/chat':
            return httpx.Response(200, json=self._chat(question, body['bot_id']), headers=headers)
        return httpx.Response(404, json={'detail': 'not found'})

    def purpose_headers(self, question: str | None = None) -> dict:
        if self.purpose is None or question in self.unmarked_questions:
            return {}
        return {PURPOSE_HEADER: self.purpose}

    def _search(self, question: str, body: dict) -> dict:
        top_k = body.get('top_k', 50)
        final_k = body.get('final_k', min(5, top_k))
        chunks = [
            (lineage, chunk) for lineage in self.search_results.get(question, [])
            for chunk in range(self.chunks_per_lineage)
        ][:top_k]
        if body.get('dedupe', 'none') == 'document':
            chunks = [(lineage, chunk) for lineage, chunk in chunks if chunk == 0]
        results = []
        for rank, (lineage, chunk) in enumerate(chunks[:final_k], start=1):
            source = {'document': f'{lineage}.md', 'document_id': f'doc-{lineage}', 'chunk_id': rank,
                      'citation_id': f'c-{lineage}-{chunk}', 'collection': self.collection, 'document_version': 3}
            if self.search_lineage:
                source['lineage_id'] = lineage
            results.append({'rank': rank, 'text': 'passage', 'scores': {}, 'source': source})
        return {'api_version': 2, 'query': question, 'results': results,
                'trace': {'index_version': 'idx-7', **self.search_trace.get(question, {})}}

    def _chat(self, question: str, bot_id: str) -> dict:
        hits = []
        for rank, lineage in enumerate(self.chat_context.get(question, []), start=1):
            hit = {'rank': rank, 'document_id': f'doc-{lineage or rank}', 'chunk_id': rank, 'used': True,
                   'cited': rank == 1, 'collection': self.collection, 'document_version': 3}
            if lineage:
                hit['lineage_id'] = lineage
            hits.append(hit)
        hits.append({'rank': len(hits) + 1, 'document_id': 'doc-dropped', 'chunk_id': 99, 'lineage_id': 'dropped',
                     'used': False})
        answer_id = self.answer_ids.get(question, str(uuid.uuid4()))
        trace = {
            'intent': 'question', 'router_mode': 'rules', 'model': 'local/model-a',
            'outcome': self.outcomes.get(question),
            'bot_version': self.bot_versions.get(question, self.bot_version),
            'usage': {'input_tokens': 120, 'output_tokens': 40},
            'retrieval': {'candidates': len(hits), 'used': len(hits) - 1, 'hits': hits,
                          'search': {'index_version': 'idx-7', 'rerank_model': 'reranker-a',
                                     **self.chat_search_trace.get(question, {})}},
        }
        if question in self.without_retrieval:
            trace['retrieval'] = None
        return {'conversation_id': str(uuid.uuid4()), 'message_id': 1, 'answer_id': answer_id, 'answer': 'Antwort',
                'sources': [], 'trace': trace, 'notices': [], 'knowledge_spaces': []}


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch) -> FakeClock:
    fake = FakeClock()
    monkeypatch.setattr(eval_runner, 'clock', fake)
    monkeypatch.setattr(eval_runner, 'sleep', fake.sleep)
    return fake


@pytest.fixture
def weave(monkeypatch, clock) -> FakeWeave:
    fake = FakeWeave()
    for case in CASES:
        fake.set_case(case['question'], list(case['expected_lineage_ids']))
    monkeypatch.setattr(
        settings,
        'weave_targets',
        {
            INSTALLATION: {
                'tenant_id': 'demo',
                'base_url': 'https://weave.test',
                'token_env': TOKEN_ENV,
                'min_interval_ms': '0',
            }
        },
    )
    monkeypatch.setenv(TOKEN_ENV, WEAVE_TOKEN)
    monkeypatch.setattr(eval_runner, 'transport', httpx.MockTransport(fake.handle))
    return fake


@pytest.fixture
def token() -> str:
    return make_token(('eval:run', 'quality:admin'), allowed_collections=('service',))


def _headers(token: str) -> dict:
    return {'Authorization': f'Bearer {token}'}


def create_golden_set(
    token: str, *, version: int = 1, cases=None, k_values=(1, 3), name: str = 'service-de'
) -> dict:
    body = {'name': name, 'version': version, 'k_values': list(k_values), 'cases': cases or CASES}
    response = client.post('/v1/golden-sets', json=body, headers=_headers(token))
    assert response.status_code in (200, 201), response.text
    return response.json()


def start_run(token: str, *, version: int = 1, baseline_id: str | None = None, **extra) -> str:
    body = {'installation_id': INSTALLATION, 'bot_id': BOT, 'golden_set': 'service-de', 'version': version}
    body.update(extra)
    if baseline_id:
        body['baseline_id'] = baseline_id
    response = client.post('/v1/eval/runs', json=body, headers=_headers(token))
    assert response.status_code == 202, response.text
    assert response.json()['status'] == 'queued'
    return response.json()['run_id']


def run_worker(max_steps: int = 100) -> int:
    steps = 0
    with SessionLocal() as db:
        while steps < max_steps and process_next_eval_step(db):
            steps += 1
    return steps


def get_run(token: str, run_id: str) -> dict:
    response = client.get(f'/v1/eval/runs/{run_id}', headers=_headers(token))
    assert response.status_code == 200, response.text
    return response.json()


def completed_run(token: str, **kwargs) -> dict:
    return completed_run_after(token, start_run(token, **kwargs))


def completed_run_after(token: str, run_id: str) -> dict:
    run_worker()
    run = get_run(token, run_id)
    assert run['status'] == 'completed', run
    return run


def test_run_measures_search_and_chat_per_case(weave, token):
    create_golden_set(token)
    run = completed_run(token)

    assert [path for path, _, _ in weave.requests] == ['/v1/search', '/v1/chat'] * 2
    for path, headers, body in weave.requests:
        assert headers['authorization'] == f'Bearer {WEAVE_TOKEN}'
        assert headers['x-weave-run-id'] == run['run_id']
        assert headers['x-weave-query-id'] in {'q1', 'q2'}
    search_body, chat_body = weave.requests[0][2], weave.requests[1][2]
    assert search_body == {'query': 'Frage eins', 'top_k': 50, 'final_k': 3, 'dedupe': 'document'}
    assert chat_body == {'bot_id': BOT, 'message': 'Frage eins'}

    assert run['result'] is None
    assert run['progress'] == {'cases': 2, 'measured': 2}
    first = run['results'][0]
    assert first['status'] == 'completed'
    assert first['outcome'] == 'answered'
    assert first['outcome_matched'] is True
    assert first['required_facts_status'] == 'not_applicable'
    assert first['metrics']['chat']['recall@1'] == 1.0
    assert first['metrics']['chat']['comparable'] is True
    assert first['metrics']['chat']['ranked_ids'] == ['line-1']
    assert [source['lineage_id'] for source in first['chat_sources']] == ['line-1']
    assert first['metrics']['search']['comparable'] is True
    assert first['metrics']['search']['ranked_ids'] == ['line-1']
    assert first['comparable'] is True
    assert first['versions']['index_version'] == 'idx-7'
    assert first['versions']['search_index_version'] == 'idx-7'
    assert first['versions']['model'] == 'local/model-a'
    assert first['versions']['bot_version'] == 'cfg-00000000000000a1'
    assert uuid.UUID(first['answer_id'])

    assert run['metrics']['coverage'] == 1.0
    assert run['metrics']['chat']['mrr'] == {'value': 1.0, 'n': 2}
    assert run['metrics']['outcome_accuracy'] == {'value': 1.0, 'n': 2}
    assert run['versions']['index_version'] == ['idx-7']
    assert run['versions']['bot_version'] == ['cfg-00000000000000a1']
    assert run['versions']['model'] == ['local/model-a']
    assert run['config']['k_values'] == [1, 3]


def test_search_without_lineage_is_not_comparable_and_not_scored(weave, token):
    weave.search_lineage = False
    create_golden_set(token)
    run = completed_run(token)
    assert not any(result['comparable'] for result in run['results'])
    assert run['results'][0]['metrics']['search']['ranked_ids'] == ['doc-line-1']
    assert run['metrics']['search']['comparable_cases'] == 0
    assert run['metrics']['search']['mrr'] == {'value': None, 'n': 0}


def test_search_recall_covers_the_largest_k_with_distinct_documents(weave, token):
    ranking = [f'line-{index}' for index in range(1, 13)]
    weave.search_results['Frage eins'] = ranking
    create_golden_set(token, cases=[{**CASES[0], 'expected_lineage_ids': ['line-7']}], k_values=(1, 3, 5, 10))
    search = completed_run(token)['results'][0]['metrics']['search']
    assert search['ranked_ids'] == ranking[:10]
    assert (search['recall@5'], search['recall@10'], search['mrr']) == (0.0, 1.0, 1 / 7)


def test_returned_answer_ids_are_flagged_benchmark(weave, token):
    stored_answer_id = new_uuid()
    envelope = load_fixture('answer_completed')
    envelope.update(event_id=new_uuid(), answer_id=stored_answer_id)
    assert post_event(client, make_token(), envelope).status_code == 202
    drain_jobs()
    late_answer_id = new_uuid()
    weave.answer_ids = {'Frage eins': stored_answer_id, 'Frage zwei': late_answer_id}

    create_golden_set(token)
    completed_run(token)

    late = load_fixture('answer_completed')
    late.update(event_id=new_uuid(), answer_id=late_answer_id)
    assert post_event(client, make_token(), late).status_code == 202
    drain_jobs()
    with SessionLocal() as db:
        flags = {str(answer.answer_id): answer.is_benchmark for answer in db.scalars(select(Answer))}
    assert flags == {stored_answer_id: True, late_answer_id: True}


def test_identical_rerun_passes(weave, token):
    create_golden_set(token)
    baseline = completed_run(token)
    candidate = completed_run(token, baseline_id=baseline['run_id'])
    assert candidate['result'] == 'pass'
    assert candidate['comparison']['summary'] == {'regressed': 0, 'incomplete': 0, 'improved': 0, 'unchanged': 2}
    assert candidate['comparison']['coverage']['value'] == 1.0


def test_changed_source_for_one_question_is_a_regression_although_aggregate_is_equal(weave, token):
    create_golden_set(token)
    weave.set_case('Frage eins', ['line-1', 'line-9'])
    weave.set_case('Frage zwei', ['line-9', 'line-2'])
    baseline = completed_run(token)

    weave.set_case('Frage eins', ['line-9', 'line-1'])
    weave.set_case('Frage zwei', ['line-2', 'line-9'])
    candidate = completed_run(token, baseline_id=baseline['run_id'])

    assert baseline['metrics']['chat'] == candidate['metrics']['chat']
    assert candidate['result'] == 'regression'
    comparison = client.get(
        f'/v1/eval/runs/{candidate["run_id"]}/compare', params={'baseline_id': baseline['run_id']},
        headers=_headers(token),
    ).json()
    assert comparison == candidate['comparison']
    assert comparison['metrics']['chat']['mrr']['delta'] == 0.0
    cases = {case['query_id']: case for case in comparison['cases']}
    assert cases['q1']['status'] == 'regressed'
    assert {change['metric'] for change in cases['q1']['changes']} == {'recall@1', 'hit@1', 'mrr'}
    assert cases['q1']['sources_changed']['chat']['baseline'] == ['line-1', 'line-9']
    assert cases['q1']['sources_changed']['chat']['candidate'] == ['line-9', 'line-1']
    assert cases['q2']['status'] == 'improved'
    groups = {(group['label'], group['value']): group for group in comparison['groups']}
    assert groups[('topic', 'lieferung')]['regressed'] == 1
    assert groups[('topic', 'versand')]['regressed'] == 0
    assert groups[('topic', 'lieferung')]['metrics']['chat']['mrr']['delta'] == -0.5


def test_identical_rerun_reports_no_bot_version_change(weave, token):
    create_golden_set(token)
    baseline = completed_run(token)
    candidate = completed_run(token, baseline_id=baseline['run_id'])
    comparison = candidate['comparison']
    assert comparison['version_changes'] == {'bot_version': {'changed': 0, 'unchanged': 2, 'unknown': 0}}
    assert all(case['version_changes']['bot_version']['changed'] is False for case in comparison['cases'])


def test_changed_bot_version_is_marked_but_not_a_regression(weave, token):
    create_golden_set(token)
    baseline = completed_run(token)
    weave.bot_versions['Frage eins'] = 'cfg-00000000000000b2'
    candidate = completed_run(token, baseline_id=baseline['run_id'])

    assert candidate['result'] == 'pass'
    assert candidate['versions']['bot_version'] == ['cfg-00000000000000a1', 'cfg-00000000000000b2']
    comparison = client.get(
        f'/v1/eval/runs/{candidate["run_id"]}/compare', params={'baseline_id': baseline['run_id']},
        headers=_headers(token),
    ).json()
    assert comparison == candidate['comparison']
    assert comparison['summary'] == {'regressed': 0, 'incomplete': 0, 'improved': 0, 'unchanged': 2}
    assert comparison['version_changes'] == {'bot_version': {'changed': 1, 'unchanged': 1, 'unknown': 0}}
    cases = {case['query_id']: case for case in comparison['cases']}
    assert cases['q1']['status'] == 'unchanged'
    assert cases['q1']['version_changes'] == {
        'bot_version': {'baseline': 'cfg-00000000000000a1', 'candidate': 'cfg-00000000000000b2', 'changed': True}
    }
    assert cases['q2']['version_changes']['bot_version']['changed'] is False


def test_missing_bot_version_is_an_unknown_version_change(weave, token):
    create_golden_set(token)
    weave.bot_version = None
    baseline = completed_run(token)
    assert 'bot_version' not in baseline['versions']
    assert baseline['results'][0]['versions']['bot_version'] is None
    weave.bot_version = 'cfg-00000000000000a1'
    weave.bot_versions['Frage zwei'] = ''
    candidate = completed_run(token, baseline_id=baseline['run_id'])
    assert candidate['result'] == 'pass'
    assert candidate['versions']['bot_version'] == ['cfg-00000000000000a1']
    assert candidate['comparison']['version_changes'] == {
        'bot_version': {'changed': 0, 'unchanged': 0, 'unknown': 2}
    }
    cases = {case['query_id']: case for case in candidate['comparison']['cases']}
    assert cases['q1']['version_changes']['bot_version'] == {
        'baseline': None, 'candidate': 'cfg-00000000000000a1', 'changed': None,
    }


def test_bot_version_change_does_not_hide_a_regression(weave, token):
    create_golden_set(token)
    baseline = completed_run(token)
    weave.outcomes['Frage zwei'] = 'clarify'
    weave.bot_version = 'cfg-00000000000000b2'
    candidate = completed_run(token, baseline_id=baseline['run_id'])
    assert candidate['result'] == 'regression'
    assert candidate['comparison']['version_changes']['bot_version']['changed'] == 2


def test_outcome_change_is_a_regression(weave, token):
    create_golden_set(token)
    baseline = completed_run(token)
    weave.outcomes['Frage zwei'] = 'clarify'
    candidate = completed_run(token, baseline_id=baseline['run_id'])
    assert candidate['result'] == 'regression'
    cases = {case['query_id']: case for case in candidate['comparison']['cases']}
    assert cases['q2']['changes'] == [
        {'measurement': 'outcome', 'metric': 'outcome_matched', 'baseline': True, 'candidate': False}
    ]


@pytest.mark.parametrize(
    'break_measurement',
    [
        lambda weave: weave.overrides.update({('/v1/chat', 'Frage zwei'): httpx.Response(422, json={})}),
        lambda weave: weave.outcomes.update({'Frage zwei': None}),
        lambda weave: weave.chat_context.update({'Frage zwei': [None]}),
    ],
    ids=['chat_rejected', 'outcome_unknown', 'lineage_missing'],
)
def test_missing_measurement_is_inconclusive(weave, token, break_measurement):
    create_golden_set(token)
    baseline = completed_run(token)
    break_measurement(weave)
    candidate = completed_run(token, baseline_id=baseline['run_id'])
    assert candidate['result'] == 'inconclusive'
    cases = {case['query_id']: case for case in candidate['comparison']['cases']}
    assert cases['q1']['status'] == 'unchanged'
    assert cases['q2']['status'] == 'incomplete'
    assert cases['q2']['missing']


def test_rejected_call_is_recorded_as_case_error(weave, token):
    create_golden_set(token)
    weave.overrides[('/v1/chat', 'Frage zwei')] = httpx.Response(422, json={'detail': 'bad'})
    run = completed_run(token)
    second = run['results'][1]
    assert second['status'] == 'error'
    assert second['error'] == 'chat:weave_rejected:422'
    assert second['metrics']['search']['ranked_ids'] == ['line-2']
    assert 'chat' not in second['metrics']
    assert run['metrics']['errors'] == 1
    assert run['metrics']['coverage'] == 0.5


@pytest.mark.parametrize(
    'search_trace, chat_trace, error',
    [
        ({'degraded': 'embedding_error', 'embedding_error': True}, {'embedding_error': True},
         'search:embedding_error,chat:embedding_error'),
        ({'degraded': 'rerank_error', 'rerank_error': True}, {'rerank_error': True},
         'search:rerank_error,chat:rerank_error'),
        ({'embedding_error': True}, {'embedding_error': True}, 'search:embedding_error,chat:embedding_error'),
        ({'degraded': 'timeout'}, {'rerank_error': True}, 'search:timeout,chat:rerank_error'),
        ({'degraded': 'fulltext_only'}, {'embedding_error': True}, 'search:fulltext_only,chat:embedding_error'),
        ({'degraded': 'fulltext_only'}, {}, 'search:fulltext_only,chat:fulltext_only'),
    ],
)
def test_search_outage_is_not_a_regression(weave, token, search_trace, chat_trace, error):
    create_golden_set(token)
    baseline = completed_run(token)
    question = 'Frage zwei'
    weave.set_case(question, [], outcome='no_context')
    weave.search_trace[question], weave.chat_search_trace[question] = search_trace, chat_trace
    candidate = completed_run(token, baseline_id=baseline['run_id'])

    first, second = candidate['results']
    assert first['status'] == 'completed' and first['error'] is None
    assert (second['status'], second['error']) == ('error', error)
    assert second['metrics'] == {} and second['comparable'] is False
    assert second['outcome'] is None and second['outcome_matched'] is None
    assert second['answer_id'] is not None
    assert candidate['metrics']['errors'] == 1
    assert candidate['metrics']['outcome_accuracy'] == {'value': 1.0, 'n': 1}
    assert candidate['metrics']['chat']['mrr'] == candidate['metrics']['search']['mrr'] == {'value': 1.0, 'n': 1}
    assert candidate['result'] == 'inconclusive'
    assert candidate['comparison']['summary']['regressed'] == 0
    assert candidate['comparison']['excluded_cases'] == [{'query_id': 'q2', 'reason': 'measurement_error'}]


def test_outage_of_the_chat_search_alone_leaves_the_case_incomplete(weave, token):
    create_golden_set(token)
    baseline = completed_run(token)
    weave.chat_context['Frage zwei'] = []
    weave.chat_search_trace['Frage zwei'] = {'embedding_error': True}
    candidate = completed_run(token, baseline_id=baseline['run_id'])
    assert candidate['results'][1]['error'] == 'chat:embedding_error'
    assert candidate['results'][1]['metrics']['search']['recall@1'] == 1.0
    cases = {case['query_id']: case['status'] for case in candidate['comparison']['cases']}
    assert (candidate['result'], cases) == ('inconclusive', {'q1': 'unchanged', 'q2': 'incomplete'})


def test_run_during_a_lasting_search_outage_measures_nothing(weave, token):
    create_golden_set(token)
    for case in CASES:
        weave.search_trace[case['question']] = {'degraded': 'embedding_error', 'embedding_error': True}
        weave.chat_search_trace[case['question']] = {'embedding_error': True}
    run_id = start_run(token)
    run_worker()
    run = get_run(token, run_id)
    assert (run['status'], run['error']) == ('failed', 'nothing_measured')


@pytest.mark.parametrize(
    'search_trace',
    [
        {'degraded': None, 'embedding_error': False, 'rerank_error': False, 'vector_candidates': 0},
        {'degraded': 'rerank_unavailable'},
        {'degraded': 'metadata_unavailable'},
        {'degraded': 'something_new'},
        {'degraded': ['timeout']},
    ],
    ids=['fulltext_mode', 'no_reranker', 'metadata', 'unknown', 'malformed'],
)
def test_search_without_an_outage_is_measured(weave, token, search_trace):
    create_golden_set(token)
    weave.search_results['Frage eins'] = []
    weave.search_trace['Frage eins'] = search_trace
    first = completed_run(token)['results'][0]
    assert (first['status'], first['error']) == ('completed', None)
    assert first['metrics']['search']['recall@1'] == 0.0


def test_regression_wins_over_missing_measurement(weave, token):
    create_golden_set(token)
    baseline = completed_run(token)
    weave.set_case('Frage eins', ['line-9'])
    weave.overrides[('/v1/chat', 'Frage zwei')] = httpx.Response(404)
    candidate = completed_run(token, baseline_id=baseline['run_id'])
    assert candidate['result'] == 'regression'
    assert candidate['comparison']['summary']['regressed'] == 1
    assert candidate['comparison']['summary']['incomplete'] == 1


def test_changed_case_versions_are_not_paired(weave, token):
    create_golden_set(token)
    baseline = completed_run(token)
    changed = [dict(CASES[0]), {**CASES[1], 'expected_lineage_ids': ['line-9']}]
    create_golden_set(token, version=2, cases=changed + [
        {'query_id': 'q3', 'question': 'Frage drei', 'expected_outcome': 'answered'},
    ])

    strict = completed_run(token, version=2, baseline_id=baseline['run_id'])
    assert strict['result'] == 'inconclusive'
    comparison = strict['comparison']
    assert comparison['excluded_cases'] == [
        {'query_id': 'q2', 'reason': 'case_changed'},
        {'query_id': 'q3', 'reason': 'not_in_baseline'},
    ]
    assert [case['query_id'] for case in comparison['cases']] == ['q1']
    assert comparison['coverage'] == {'paired': 1, 'cases': 3, 'value': 1 / 3, 'min_coverage': 0.8}

    lenient = completed_run(token, version=2, baseline_id=baseline['run_id'], min_coverage=0.3)
    assert lenient['result'] == 'pass'


def test_rate_limit_honours_retry_after(weave, token, clock):
    create_golden_set(token)
    weave.scripted = [httpx.Response(429, headers={'Retry-After': '7'})]
    run_id = start_run(token)

    assert run_worker(max_steps=1) == 1
    assert len(weave.requests) == 1
    assert run_worker() == 0
    assert len(weave.requests) == 1
    assert get_run(token, run_id)['status'] == 'running'

    clock.now += 6.9
    assert run_worker() == 0
    clock.now += 0.2
    run_worker()
    run = get_run(token, run_id)
    assert run['status'] == 'completed'
    assert [result['status'] for result in run['results']] == ['completed', 'completed']
    assert len(weave.requests) == 5


def test_rate_limit_without_retry_after_backs_off_and_finally_records_error(weave, token, clock):
    create_golden_set(token, cases=[CASES[0]])
    weave.scripted = [httpx.Response(429) for _ in range(MAX_CASE_RETRIES + 1)]
    run_id = start_run(token)
    delays = []
    for _ in range(MAX_CASE_RETRIES):
        assert run_worker(max_steps=1) == 1
        with SessionLocal() as db:
            state = load_target_state(db, INSTALLATION)
        delays.append(state.blocked_until - clock.now)
        clock.now = state.blocked_until
    assert delays == [5.0, 10.0, 20.0, 40.0, 80.0]
    run_worker()
    run = get_run(token, run_id)
    assert (run['status'], run['error']) == ('failed', 'nothing_measured')
    assert run['results'][0]['status'] == 'error'
    assert run['results'][0]['error'] == 'rate_limited'


def test_requests_are_paced_per_target(weave, token, clock, monkeypatch):
    monkeypatch.setitem(settings.weave_targets[INSTALLATION], 'min_interval_ms', '1500')
    create_golden_set(token)
    completed_run(token)
    assert clock.sleeps == [1.5, 1.5, 1.5]


def test_cancel_queued_run(weave, token):
    create_golden_set(token)
    run_id = start_run(token)
    response = client.post(f'/v1/eval/runs/{run_id}/cancel', headers=_headers(token))
    assert response.status_code == 202
    assert response.json() == {'run_id': run_id, 'status': 'cancelled', 'cancel_requested': True}
    assert run_worker() == 0
    assert weave.requests == []
    assert get_run(token, run_id)['status'] == 'cancelled'
    assert client.post(f'/v1/eval/runs/{run_id}/cancel', headers=_headers(token)).status_code == 202


def test_cancel_running_run_stops_after_current_case(weave, token):
    create_golden_set(token)
    run_id = start_run(token)
    assert run_worker(max_steps=1) == 1
    assert get_run(token, run_id)['status'] == 'running'

    response = client.post(f'/v1/eval/runs/{run_id}/cancel', headers=_headers(token))
    assert response.status_code == 202
    assert response.json() == {'run_id': run_id, 'status': 'running', 'cancel_requested': True}
    run_worker()
    run = get_run(token, run_id)
    assert run['status'] == 'cancelled'
    assert run['progress'] == {'cases': 2, 'measured': 1}
    assert len(weave.requests) == 2

    completed = completed_run(token)
    finished = client.post(f'/v1/eval/runs/{completed["run_id"]}/cancel', headers=_headers(token))
    assert finished.status_code == 409
    assert finished.json()['code'] == 'run_finished'
    compare = client.get(f'/v1/eval/runs/{completed["run_id"]}/compare', params={'baseline_id': run_id},
                         headers=_headers(token))
    assert compare.status_code == 409


def test_weave_auth_failure_fails_run(weave, token):
    create_golden_set(token)
    weave.scripted = [httpx.Response(401)]
    run_id = start_run(token)
    run_worker()
    run = get_run(token, run_id)
    assert run['status'] == 'failed'
    assert run['error'] == 'weave_auth_failed'
    assert len(weave.requests) == 1


@pytest.mark.parametrize(
    'response',
    [httpx.Response(403), httpx.Response(403, json={'detail': 'Forbidden'}), httpx.Response(403, json=['x']),
     httpx.Response(403, content=b'benchmark_not_allowed')],
)
def test_plain_forbidden_search_fails_run_as_auth_failure(weave, token, response):
    create_golden_set(token)
    weave.scripted = [response]
    run_id = start_run(token)
    run_worker()
    run = get_run(token, run_id)
    assert (run['status'], run['error']) == ('failed', 'weave_auth_failed')
    assert [path for path, _, _ in weave.requests] == ['/v1/search']


@pytest.mark.parametrize('allow_unmarked', [False, True])
def test_benchmark_not_allowed_search_fails_run_as_benchmark_unsupported(weave, token, monkeypatch, allow_unmarked):
    monkeypatch.setitem(settings.weave_targets[INSTALLATION], 'allow_unmarked', allow_unmarked)
    create_golden_set(token)
    weave.scripted = [httpx.Response(403, json={'detail': 'benchmark_not_allowed'})]
    run_id = start_run(token)
    run_worker()
    run = get_run(token, run_id)
    assert (run['status'], run['error']) == ('failed', 'benchmark_unsupported')
    assert [path for path, _, _ in weave.requests] == ['/v1/search']
    assert run['results'] == []


def test_benchmark_not_allowed_chat_fails_run_as_benchmark_unsupported(weave, token):
    create_golden_set(token)
    weave.chat_failures = [httpx.Response(403, json={'detail': 'benchmark_not_allowed'})]
    run_id = start_run(token)
    run_worker()
    run = get_run(token, run_id)
    assert (run['status'], run['error']) == ('failed', 'benchmark_unsupported')
    assert [path for path, _, _ in weave.requests] == ['/v1/search', '/v1/chat']
    assert run['results'] == []


def test_missing_target_token_fails_run(weave, token, monkeypatch):
    create_golden_set(token)
    run_id = start_run(token)
    monkeypatch.delenv(TOKEN_ENV)
    run_worker()
    run = get_run(token, run_id)
    assert run['status'] == 'failed'
    assert run['error'] == 'target_token_missing'
    assert weave.requests == []


def test_create_run_validation(weave, token):
    create_golden_set(token)
    url = '/v1/eval/runs'
    body = {'installation_id': INSTALLATION, 'bot_id': BOT, 'golden_set': 'service-de', 'version': 1}

    def post(payload, credential=token):
        return client.post(url, json=payload, headers=_headers(credential))

    assert post({**body, 'version': 9}).json()['code'] == 'golden_set_not_found'
    unknown = post({**body, 'installation_id': 'weave-us-01'}, make_token(('eval:run',), installation_id=None))
    assert (unknown.status_code, unknown.json()['code']) == (422, 'unknown_target')
    forbidden = post({**body, 'installation_id': 'weave-us-01'})
    assert (forbidden.status_code, forbidden.json()['code']) == (403, 'installation_forbidden')
    assert post(body, make_token(('analytics:read',))).status_code == 403
    assert post({**body, 'target_url': 'https://evil.test'}).status_code == 422

    queued = start_run(token)
    invalid = post({**body, 'baseline_id': queued})
    assert (invalid.status_code, invalid.json()['code']) == (422, 'invalid_baseline')
    assert post({**body, 'baseline_id': str(uuid.uuid4())}).json()['code'] == 'invalid_baseline'


def test_runs_are_tenant_and_installation_scoped(weave, token):
    create_golden_set(token)
    run_id = start_run(token)
    other_tenant = make_token(('eval:run',), tenant_id='other')
    assert client.get(f'/v1/eval/runs/{run_id}', headers=_headers(other_tenant)).status_code == 404
    other_installation = make_token(('eval:run',), installation_id='weave-us-01')
    assert client.get(f'/v1/eval/runs/{run_id}', headers=_headers(other_installation)).status_code == 404
    assert client.post(f'/v1/eval/runs/{run_id}/cancel', headers=_headers(other_installation)).status_code == 404
    assert client.get('/v1/eval/runs', headers=_headers(other_installation)).json()['items'] == []


def test_list_runs_with_cursor_and_filters(weave, token):
    create_golden_set(token)
    first = completed_run(token)['run_id']
    second = start_run(token)
    third = start_run(token)

    page = client.get('/v1/eval/runs', params={'limit': 2}, headers=_headers(token)).json()
    assert [item['run_id'] for item in page['items']] == [third, second]
    rest = client.get('/v1/eval/runs', params={'limit': 2, 'cursor': page['next_cursor']},
                      headers=_headers(token)).json()
    assert [item['run_id'] for item in rest['items']] == [first]
    assert rest['next_cursor'] is None

    completed = client.get('/v1/eval/runs', params={'status': 'completed'}, headers=_headers(token)).json()
    assert [item['run_id'] for item in completed['items']] == [first]
    assert completed['items'][0]['golden_set'] == 'service-de'


def test_compare_requires_baseline(weave, token):
    create_golden_set(token)
    run = completed_run(token)
    response = client.get(f'/v1/eval/runs/{run["run_id"]}/compare', headers=_headers(token))
    assert (response.status_code, response.json()['code']) == (422, 'missing_baseline')
    missing = client.get(f'/v1/eval/runs/{run["run_id"]}/compare', params={'baseline_id': str(uuid.uuid4())},
                         headers=_headers(token))
    assert missing.status_code == 404


def test_worker_run_once_executes_eval_steps(weave, token):
    from app.worker import run_once

    create_golden_set(token)
    run_id = start_run(token)
    while run_once():
        pass
    assert get_run(token, run_id)['status'] == 'completed'
    with SessionLocal() as db:
        assert len(db.scalars(select(EvalResult)).all()) == 2


def test_target_lock_is_a_no_op_on_sqlite():
    with SessionLocal() as db, target_lock(db, INSTALLATION) as acquired:
        assert acquired is True
    with SessionLocal() as db:
        assert db.scalars(select(EvalRun)).all() == []


@pytest.mark.postgres
def test_eval_run_on_postgres_with_exclusive_target_lock(pg_sessions, pg_client, weave):  # noqa: F811
    from tests.test_postgres import _token

    pg_token = _token(pg_sessions, scopes=('eval:run', 'quality:admin'), allowed_collections=('service',))
    body = {'name': 'service-de', 'version': 1, 'k_values': [1, 3], 'cases': CASES}
    assert pg_client.post('/v1/golden-sets', json=body, headers=_headers(pg_token)).status_code == 201
    run_body = {'installation_id': INSTALLATION, 'bot_id': BOT, 'golden_set': 'service-de', 'version': 1}
    response = pg_client.post('/v1/eval/runs', json=run_body, headers=_headers(pg_token))
    assert response.status_code == 202
    run_id = uuid.UUID(response.json()['run_id'])

    with pg_sessions() as holder, pg_sessions() as other:
        with target_lock(holder, INSTALLATION) as held:
            assert held is True
            with target_lock(other, INSTALLATION) as second:
                assert second is False
            assert process_next_eval_step(other) is False
        assert weave.requests == []

    with pg_sessions() as db:
        while process_next_eval_step(db):
            pass
    run = pg_client.get(f'/v1/eval/runs/{run_id}', headers=_headers(pg_token)).json()
    assert run['status'] == 'completed'
    assert [result['metrics']['chat']['recall@1'] for result in run['results']] == [1.0, 1.0]
    assert len(weave.requests) == 4


def _get(token: str, path: str, **params):
    return client.get(path, params=params, headers=_headers(token))


def test_eval_data_requires_every_touched_collection(weave, token):
    create_golden_set(token)
    queued = start_run(token)
    no_collections = make_token(('eval:run',))
    assert _get(no_collections, f'/v1/eval/runs/{queued}').status_code == 404
    assert _get(no_collections, '/v1/eval/runs').json()['items'] == []
    assert _get(make_token(('eval:run',), allowed_collections=('other',)), f'/v1/eval/runs/{queued}').status_code == 200

    weave.collection = 'hr-confidential'
    run_worker()
    narrow = make_token(('eval:run',), allowed_collections=('service',))
    response = _get(narrow, f'/v1/eval/runs/{queued}')
    assert (response.status_code, response.json()['code']) == (404, 'run_not_found')
    assert _get(narrow, '/v1/eval/runs').json()['items'] == []
    wide = make_token(('eval:run',), allowed_collections=('service', 'hr-confidential'))
    assert _get(wide, f'/v1/eval/runs/{queued}').status_code == 200
    assert [item['run_id'] for item in _get(wide, '/v1/eval/runs').json()['items']] == [queued]


def test_missing_collection_counts_as_none_sentinel(weave, token):
    create_golden_set(token)
    weave.collection = None
    run = start_run(token)
    run_worker()
    assert _get(token, f'/v1/eval/runs/{run}').status_code == 404
    assert _get(make_token(('eval:run',), allowed_collections=('__none__',)), f'/v1/eval/runs/{run}').status_code == 200


def test_comparison_inherits_the_baseline_collections(weave):
    wide = make_token(('eval:run', 'quality:admin'), allowed_collections=('service', 'hr-confidential'))
    create_golden_set(wide)
    weave.collection = 'hr-confidential'
    baseline = completed_run(wide)
    weave.collection = 'service'
    candidate = completed_run(wide, baseline_id=baseline['run_id'])
    assert candidate['comparison'] is not None
    narrow = make_token(('eval:run',), allowed_collections=('service',))
    assert _get(narrow, f'/v1/eval/runs/{candidate["run_id"]}').status_code == 404
    compare = _get(narrow, f'/v1/eval/runs/{candidate["run_id"]}/compare', baseline_id=baseline['run_id'])
    assert compare.status_code == 404


def test_compare_rejects_baselines_create_run_would_reject(weave, token, monkeypatch):
    monkeypatch.setitem(settings.weave_targets, 'other-inst', dict(settings.weave_targets[INSTALLATION]))
    tenant_wide = make_token(('eval:run', 'quality:admin'), installation_id=None, allowed_collections=('service',))
    create_golden_set(tenant_wide)
    create_golden_set(tenant_wide, name='other-set')
    run = completed_run(tenant_wide)
    other_installation = completed_run(tenant_wide, installation_id='other-inst')
    other_set = completed_run(tenant_wide, golden_set='other-set')
    for baseline_id in (other_installation['run_id'], other_set['run_id'], run['run_id']):
        response = _get(tenant_wide, f'/v1/eval/runs/{run["run_id"]}/compare', baseline_id=baseline_id)
        assert (response.status_code, response.json()['code']) == (422, 'invalid_baseline')


def test_chat_without_retrieval_is_not_a_zero_measurement(weave, token):
    create_golden_set(token)
    baseline = completed_run(token)
    weave.without_retrieval.add('Frage zwei')
    candidate = completed_run(token, baseline_id=baseline['run_id'])
    second = candidate['results'][1]
    assert 'chat' not in second['metrics'] and second['chat_sources'] == []
    assert candidate['result'] == 'inconclusive'
    cases = {case['query_id']: case for case in candidate['comparison']['cases']}
    assert cases['q2']['status'] == 'incomplete' and 'chat' in cases['q2']['missing']


@pytest.mark.parametrize(
    'trace',
    [
        {},
        {'retrieval': None},
        {'retrieval': {'hits': [{'used': True, 'lineage_id': 'x'}]}, 'timings_ms': {'n8n_ms': 5}},
    ],
    ids=['no_trace', 'no_retrieval', 'n8n'],
)
def test_chat_context_is_unknown_without_retrieval(trace):
    assert chat_context(trace) is None


def test_chat_context_is_empty_when_retrieval_used_nothing():
    assert chat_context({'retrieval': {'hits': [{'used': False, 'lineage_id': 'x'}]}}) == []


INDETERMINATE_CHAT_FAILURES = [
    (httpx.ReadTimeout('slow'), 'chat:timeout'),
    (httpx.RemoteProtocolError('closed'), 'chat:transport_error'),
    (httpx.Response(500), 'chat:server_error:500'),
    (httpx.Response(504), 'chat:server_error:504'),
]


def _fail_chat_once(weave: FakeWeave, failure) -> None:
    if isinstance(failure, Exception):
        weave.errors = [None, failure]
    else:
        weave.chat_failures = [failure]


@pytest.mark.parametrize(('failure', 'code'), INDETERMINATE_CHAT_FAILURES)
def test_unmarked_chat_that_may_have_reached_weave_is_not_retried(weave, token, monkeypatch, failure, code):
    monkeypatch.setitem(settings.weave_targets[INSTALLATION], 'allow_unmarked', True)
    weave.purpose = None
    create_golden_set(token, cases=[CASES[0]])
    if isinstance(failure, Exception):
        weave.errors = [None, failure]
    else:
        weave.overrides[('/v1/chat', CASES[0]['question'])] = failure
    run = completed_run(token)
    assert [path for path, _, _ in weave.requests] == ['/v1/search', '/v1/chat']
    assert run['results'][0]['status'] == 'error'
    assert run['results'][0]['error'] == code


@pytest.mark.parametrize(('failure', 'code'), INDETERMINATE_CHAT_FAILURES)
def test_marked_chat_failure_is_retried_with_backoff(weave, token, clock, failure, code):
    create_golden_set(token, cases=[CASES[0]])
    _fail_chat_once(weave, failure)
    run_id = start_run(token)
    assert run_worker(max_steps=1) == 1
    with SessionLocal() as db:
        state = load_target_state(db, INSTALLATION)
        assert list(db.get(EvalRun, uuid.UUID(run_id)).case_attempts.values()) == [1]
    assert state.blocked_until - clock.now == 5.0
    assert run_worker() == 0
    clock.now = state.blocked_until
    run_worker()
    run = get_run(token, run_id)
    assert run['status'] == 'completed'
    assert run['results'][0]['status'] == 'completed'
    assert run['results'][0]['error'] is None
    assert [path for path, _, _ in weave.requests] == ['/v1/search', '/v1/chat'] * 2


def test_marked_chat_failure_honours_retry_after(weave, token, clock):
    create_golden_set(token, cases=[CASES[0]])
    _fail_chat_once(weave, httpx.Response(500, headers={'Retry-After': '42'}))
    run_id = start_run(token)
    run_worker(max_steps=1)
    with SessionLocal() as db:
        assert load_target_state(db, INSTALLATION).blocked_until - clock.now == 42.0
    clock.now += 42
    run_worker()
    assert get_run(token, run_id)['results'][0]['status'] == 'completed'


def test_marked_chat_failure_keeps_the_attempt_cap(weave, token, clock):
    create_golden_set(token, cases=[CASES[0]])
    weave.overrides[('/v1/chat', CASES[0]['question'])] = httpx.Response(504)
    run_id = start_run(token)
    for _ in range(MAX_CASE_RETRIES + 1):
        run_worker(max_steps=1)
        with SessionLocal() as db:
            clock.now = max(clock.now, load_target_state(db, INSTALLATION).blocked_until)
    run_worker()
    run = get_run(token, run_id)
    assert (run['status'], run['error']) == ('failed', 'weave_unavailable')
    assert (run['results'][0]['status'], run['results'][0]['error']) == ('error', 'weave_unavailable')
    assert [path for path, _, _ in weave.requests] == ['/v1/search', '/v1/chat'] * (MAX_CASE_RETRIES + 1)


def test_run_fails_when_weave_does_not_confirm_benchmark_purpose(weave, token):
    weave.purpose = None
    create_golden_set(token)
    run_id = start_run(token)
    run_worker()
    run = get_run(token, run_id)
    assert (run['status'], run['error']) == ('failed', 'benchmark_unsupported')
    assert [path for path, _, _ in weave.requests] == ['/v1/search']
    assert run['results'] == []


def test_purpose_header_value_is_compared_case_insensitively(weave, token):
    weave.purpose = ' Benchmark '
    create_golden_set(token)
    assert [result['status'] for result in completed_run(token)['results']] == ['completed', 'completed']


def test_other_purpose_value_is_not_a_confirmation(weave, token):
    weave.purpose = 'production'
    create_golden_set(token)
    run_id = start_run(token)
    run_worker()
    assert get_run(token, run_id)['error'] == 'benchmark_unsupported'
    assert [path for path, _, _ in weave.requests] == ['/v1/search']


def test_purpose_header_is_checked_before_every_chat_call(weave, token):
    weave.unmarked_questions = {CASES[1]['question']}
    create_golden_set(token)
    run_id = start_run(token)
    run_worker()
    run = get_run(token, run_id)
    assert (run['status'], run['error']) == ('failed', 'benchmark_unsupported')
    assert [result['query_id'] for result in run['results']] == ['q1']
    assert [path for path, _, _ in weave.requests] == ['/v1/search', '/v1/chat', '/v1/search']


@pytest.mark.parametrize(('marked', 'expected_paths'), [(True, ['/v1/search', '/v1/chat']), (False, ['/v1/search'])])
def test_rejected_search_counts_as_confirmation_only_with_purpose_header(weave, token, marked, expected_paths):
    create_golden_set(token, cases=[CASES[0]])
    headers = weave.purpose_headers() if marked else {}
    weave.overrides[('/v1/search', CASES[0]['question'])] = httpx.Response(422, json={}, headers=headers)
    run_id = start_run(token)
    run_worker()
    run = get_run(token, run_id)
    assert [path for path, _, _ in weave.requests] == expected_paths
    if marked:
        assert run['status'] == 'completed'
        assert run['results'][0]['error'] == 'search:weave_rejected:422'
    else:
        assert (run['status'], run['error']) == ('failed', 'benchmark_unsupported')


@pytest.mark.parametrize('allow_unmarked', [True, 'true', 'TRUE'])
def test_allow_unmarked_target_runs_without_purpose_header(weave, token, monkeypatch, allow_unmarked):
    monkeypatch.setitem(settings.weave_targets[INSTALLATION], 'allow_unmarked', allow_unmarked)
    weave.purpose = None
    create_golden_set(token)
    run = completed_run(token)
    assert [result['status'] for result in run['results']] == ['completed', 'completed']
    assert [path for path, _, _ in weave.requests] == ['/v1/search', '/v1/chat'] * 2


@pytest.mark.parametrize('allow_unmarked', [False, 'false'])
def test_disabled_allow_unmarked_still_requires_purpose_header(weave, token, monkeypatch, allow_unmarked):
    monkeypatch.setitem(settings.weave_targets[INSTALLATION], 'allow_unmarked', allow_unmarked)
    weave.purpose = None
    create_golden_set(token)
    run_id = start_run(token)
    run_worker()
    assert get_run(token, run_id)['error'] == 'benchmark_unsupported'


@pytest.mark.parametrize(
    ('key', 'value'),
    [('allow_unmarked', 'yes'), ('allow_unmarked', ''), ('base_url', True), ('token_env', True),
     ('min_interval_ms', False), ('timeout_seconds', True)],
)
def test_invalid_target_setting_fails_run(weave, token, monkeypatch, key, value):
    monkeypatch.setitem(settings.weave_targets[INSTALLATION], key, value)
    create_golden_set(token)
    run_id = start_run(token)
    run_worker()
    assert get_run(token, run_id)['error'] == 'target_invalid'
    assert weave.requests == []


@pytest.mark.parametrize('tenant', [{}, {'tenant_id': ' '}, {'tenant_id': True}])
def test_weave_targets_setting_requires_a_tenant(monkeypatch, tenant):
    from app.core.config import Settings

    monkeypatch.setenv('PULSE_WEAVE_TARGETS', json.dumps({INSTALLATION: {'base_url': 'https://weave.test', **tenant}}))
    with pytest.raises(ValueError, match='requires a tenant_id'):
        Settings()


def test_targets_of_other_tenants_cannot_be_used(weave, token, monkeypatch):
    foreign = make_token(
        ('eval:run', 'quality:admin'), tenant_id='other', installation_id=None, allowed_collections=('service',)
    )
    create_golden_set(foreign)
    body = {'installation_id': INSTALLATION, 'bot_id': BOT, 'golden_set': 'service-de', 'version': 1}
    response = client.post('/v1/eval/runs', json=body, headers=_headers(foreign))
    assert (response.status_code, response.json()['code']) == (422, 'unknown_target')

    create_golden_set(token)
    run_id = start_run(token)
    monkeypatch.setitem(settings.weave_targets[INSTALLATION], 'tenant_id', 'other')
    run_worker()
    assert get_run(token, run_id)['error'] == 'target_not_configured'
    assert weave.requests == []


def test_weave_targets_setting_accepts_json_booleans(monkeypatch):
    from app.core.config import Settings

    targets = {
        INSTALLATION: {
            'tenant_id': 'demo',
            'base_url': 'https://weave.test',
            'token_env': TOKEN_ENV,
            'allow_unmarked': True,
        }
    }
    monkeypatch.setenv('PULSE_WEAVE_TARGETS', json.dumps(targets))
    assert Settings().weave_targets == targets

    targets[INSTALLATION]['min_interval_ms'] = 500
    monkeypatch.setenv('PULSE_WEAVE_TARGETS', json.dumps(targets))
    with pytest.raises(ValueError):
        Settings()


def test_benchmark_purpose_answers_of_a_run_are_flagged_and_keep_run_and_query_ids(weave, token, clock):
    create_golden_set(token, cases=[CASES[0]])
    returned_answer_id = new_uuid()
    weave.answer_ids = {CASES[0]['question']: returned_answer_id}
    _fail_chat_once(weave, httpx.Response(500))
    run_id = start_run(token)
    run_worker(max_steps=1)
    with SessionLocal() as db:
        clock.now = load_target_state(db, INSTALLATION).blocked_until
    run = completed_run_after(token, run_id)
    assert run['results'][0]['answer_id'] == returned_answer_id

    retried_answer_id = new_uuid()
    for answer_id, fixture in ((retried_answer_id, 'answer_failed'), (returned_answer_id, 'answer_completed')):
        envelope = load_fixture(fixture)
        envelope.update(event_id=new_uuid(), answer_id=answer_id, purpose='benchmark', run_id=run_id,
                        query_id=CASES[0]['query_id'])
        assert post_event(client, make_token(), envelope).status_code == 202
    drain_jobs()
    with SessionLocal() as db:
        answers = {str(answer.answer_id): answer for answer in db.scalars(select(Answer))}
    assert set(answers) == {retried_answer_id, returned_answer_id}
    for answer in answers.values():
        assert answer.is_benchmark is True
        assert (answer.purpose, answer.run_id, answer.query_id) == ('benchmark', run_id, CASES[0]['query_id'])


def test_chat_that_never_reached_weave_is_retried(weave, token, clock):
    create_golden_set(token, cases=[CASES[0]])
    weave.errors = [None, httpx.ConnectError('refused')]
    run_id = start_run(token)
    run_worker(max_steps=2)
    with SessionLocal() as db:
        state = load_target_state(db, INSTALLATION)
        assert db.get(EvalRun, uuid.UUID(run_id)).case_attempts
    clock.now = state.blocked_until
    run_worker()
    run = get_run(token, run_id)
    assert run['results'][0]['status'] == 'completed'
    assert [path for path, _, _ in weave.requests] == ['/v1/search', '/v1/chat'] * 2


def test_default_target_timeout_outlasts_weave_chat_timeout(weave):
    settings.weave_targets[INSTALLATION].pop('timeout_seconds', None)
    assert eval_runner.resolve_target('demo', INSTALLATION).timeout_seconds >= 900


def test_rate_limit_block_and_case_attempts_are_shared_through_the_database(weave, token, clock):
    create_golden_set(token, cases=[CASES[0]])
    weave.scripted = [httpx.Response(429, headers={'Retry-After': '60'})]
    run_id = start_run(token)
    assert run_worker(max_steps=1) == 1
    with SessionLocal() as db:
        target = db.get(EvalTarget, INSTALLATION)
        assert target.blocked_until is not None
        run = db.get(EvalRun, uuid.UUID(run_id))
        assert list(run.case_attempts.values()) == [1]

    second_run = start_run(token)
    assert run_worker() == 0
    assert len(weave.requests) == 1
    assert get_run(token, second_run)['status'] == 'queued'

    clock.now += 61
    run_worker()
    run = get_run(token, run_id)
    assert run['status'] == 'completed'
    with SessionLocal() as db:
        assert db.get(EvalRun, uuid.UUID(run_id)).case_attempts == {}


def test_retry_budget_survives_a_restart(weave, token, clock):
    create_golden_set(token, cases=[CASES[0]])
    weave.scripted = [httpx.Response(503) for _ in range(MAX_CASE_RETRIES + 1)]
    run_id = start_run(token)
    for attempt in range(1, MAX_CASE_RETRIES + 1):
        assert run_worker(max_steps=1) == 1
        with SessionLocal() as db:
            assert list(db.get(EvalRun, uuid.UUID(run_id)).case_attempts.values()) == [attempt]
            clock.now = load_target_state(db, INSTALLATION).blocked_until
            save_target_state(db, INSTALLATION, TargetState())
            db.commit()
    run_worker()
    run = get_run(token, run_id)
    assert run['results'][0]['status'] == 'error'
    assert len(weave.requests) == MAX_CASE_RETRIES + 1


def test_blocked_target_does_not_starve_other_targets(weave, token, clock, monkeypatch):
    monkeypatch.setitem(settings.weave_targets, 'other-inst', dict(settings.weave_targets[INSTALLATION]))
    create_golden_set(token)
    for _ in range(25):
        start_run(token)
    with SessionLocal() as db:
        save_target_state(db, INSTALLATION, TargetState(blocked_until=clock.now + 300))
        db.commit()
    other = make_token(('eval:run',), installation_id='other-inst', allowed_collections=('service',))
    response = client.post(
        '/v1/eval/runs',
        json={'installation_id': 'other-inst', 'bot_id': BOT, 'golden_set': 'service-de', 'version': 1},
        headers=_headers(other),
    )
    other_run = response.json()['run_id']
    run_worker()
    assert get_run(other, other_run)['status'] == 'completed'
    assert len(weave.requests) == 4


def test_unmeasured_cases_do_not_count_as_unchanged(weave, token, clock):
    cases = _numbered_cases(weave, 3)
    create_golden_set(token, cases=cases)
    baseline = completed_run(token)
    for case in cases[:2]:
        weave.overrides[('/v1/search', case['question'])] = httpx.Response(503)
    run_id = start_run(token, baseline_id=baseline['run_id'])
    run_worker_through_backoff(clock)
    candidate = get_run(token, run_id)
    assert candidate['status'] == 'completed'
    assert [result['status'] for result in candidate['results']] == ['error', 'error', 'completed']
    assert candidate['result'] == 'inconclusive'
    assert candidate['comparison']['coverage']['paired'] == 1
    assert candidate['comparison']['excluded_cases'] == [
        {'query_id': case['query_id'], 'reason': 'measurement_error'} for case in cases[:2]
    ]


def _numbered_cases(weave: FakeWeave, count: int) -> list[dict]:
    cases = [
        {'query_id': f'q{index}', 'question': f'Frage {index}', 'expected_outcome': 'answered',
         'expected_lineage_ids': [f'line-{index}']}
        for index in range(count)
    ]
    for case in cases:
        weave.set_case(case['question'], list(case['expected_lineage_ids']))
    return cases


def run_worker_through_backoff(clock: FakeClock, max_steps: int = 200) -> None:
    for _ in range(max_steps):
        if run_worker(max_steps=1):
            continue
        with SessionLocal() as db:
            blocked_until = load_target_state(db, INSTALLATION).blocked_until
        if blocked_until <= clock.now:
            return
        clock.now = blocked_until
    raise AssertionError('worker did not finish')


def test_run_fails_after_three_consecutive_unavailable_cases(weave, token, clock):
    cases = _numbered_cases(weave, 20)
    create_golden_set(token, cases=cases)
    for case in cases[2:]:
        weave.overrides[('/v1/search', case['question'])] = httpx.Response(503)
    run_id = start_run(token)
    waiting = start_run(token)
    run_worker_through_backoff(clock)
    run = get_run(token, run_id)
    assert (run['status'], run['error']) == ('failed', 'weave_unavailable')
    assert [result['error'] for result in run['results']] == [None, None] + ['weave_unavailable'] * 3
    assert run['finished_at'] is not None
    assert get_run(token, waiting)['status'] == 'failed'


def test_unavailable_cases_with_a_success_between_them_do_not_fail_the_run(weave, token, clock):
    cases = _numbered_cases(weave, 5)
    create_golden_set(token, cases=cases)
    for index in (0, 1, 3, 4):
        weave.overrides[('/v1/search', cases[index]['question'])] = httpx.Response(503)
    run_id = start_run(token)
    run_worker_through_backoff(clock)
    run = get_run(token, run_id)
    assert run['status'] == 'completed'
    assert run['metrics']['errors'] == 4


def test_run_without_any_measurement_fails(weave, token):
    create_golden_set(token)
    baseline = completed_run(token)
    for case in CASES:
        for path in ('/v1/search', '/v1/chat'):
            weave.overrides[(path, case['question'])] = httpx.Response(
                422, json={}, headers=weave.purpose_headers()
            )
    run_id = start_run(token, baseline_id=baseline['run_id'])
    run_worker()
    run = get_run(token, run_id)
    assert (run['status'], run['error'], run['result']) == ('failed', 'nothing_measured', None)
    assert run['metrics']['errors'] == 2


def test_failed_chat_call_makes_the_case_incomplete(weave, token):
    create_golden_set(token, cases=[
        {'query_id': 'q1', 'question': 'Frage eins', 'expected_outcome': 'answered'},
    ])
    baseline = completed_run(token)
    weave.overrides[('/v1/chat', 'Frage eins')] = httpx.Response(422, json={})
    candidate = completed_run(token, baseline_id=baseline['run_id'])
    assert candidate['result'] == 'inconclusive'
    case = candidate['comparison']['cases'][0]
    assert case['status'] == 'incomplete' and case['missing'] == ['outcome', 'chat']


def test_cases_without_evaluated_expectation_never_pass(weave, token):
    create_golden_set(token, cases=[
        {'query_id': 'facts', 'question': 'Frage eins', 'required_facts': ['30 Tage']},
        {'query_id': 'none', 'question': 'Frage zwei'},
    ])
    baseline = completed_run(token)
    for case in CASES:
        weave.set_case(case['question'], [], outcome='no_context')
    candidate = completed_run(token, baseline_id=baseline['run_id'], min_coverage=0.0)
    comparison = candidate['comparison']
    assert candidate['result'] == 'inconclusive'
    assert comparison['coverage']['value'] == 0.5
    assert comparison['excluded_cases'] == [{'query_id': 'none', 'reason': 'no_expectation'}]
    assert [(case['status'], case['missing']) for case in comparison['cases']] == [('incomplete', ['required_facts'])]


def test_required_facts_do_not_hide_a_regression(weave, token):
    create_golden_set(token, cases=[{**CASES[0], 'required_facts': ['30 Tage']}])
    baseline = completed_run(token)
    weave.set_case('Frage eins', ['line-9'])
    assert completed_run(token, baseline_id=baseline['run_id'])['result'] == 'regression'


def _runs_with_k_values(token, weave, cases, baseline_k, candidate_k, change=lambda: None) -> dict:
    create_golden_set(token, cases=cases, k_values=baseline_k)
    baseline = completed_run(token)
    change()
    create_golden_set(token, version=2, cases=cases, k_values=candidate_k)
    return completed_run(token, version=2, baseline_id=baseline['run_id'])


def test_lost_source_is_found_across_different_k_values(weave, token):
    cases = [{**CASES[0], 'expected_lineage_ids': ['line-1', 'a']}]
    weave.set_case('Frage eins', ['line-1', 'a', 'b'])
    candidate = _runs_with_k_values(
        token, weave, cases, (1,), (3,), lambda: weave.set_case('Frage eins', ['line-1', 'x', 'y'])
    )
    assert candidate['result'] == 'regression'
    case = candidate['comparison']['cases'][0]
    assert {'measurement': 'chat', 'metric': 'recall@3', 'baseline': 1.0, 'candidate': 0.5} in case['changes']
    assert candidate['comparison']['metrics']['chat']['recall@3'] == {
        'baseline': 1.0, 'candidate': 0.5, 'delta': -0.5, 'n': 1,
    }


def test_missing_baseline_depth_is_reported_and_unchanged_sources_are_not(weave, token):
    weave.set_case('Frage eins', ['line-1', 'a', 'b'])
    candidate = _runs_with_k_values(token, weave, [CASES[0]], (1,), (1, 3))
    comparison = candidate['comparison']
    assert candidate['result'] == 'inconclusive'
    case = comparison['cases'][0]
    assert (case['status'], case['missing'], case['changes']) == ('incomplete', ['search'], [])
    assert case['sources_changed'] == {}
    assert comparison['metrics']['search']['recall@1']['n'] == 1
    assert comparison['metrics']['search']['recall@3'] == {
        'baseline': None, 'candidate': None, 'delta': None, 'n': 0,
    }
    assert comparison['metrics']['chat']['recall@3']['n'] == 1


def test_deeper_baseline_is_evaluated_at_the_candidate_k_values(weave, token):
    weave.set_case('Frage eins', ['x', 'y', 'z', 'line-1', 'v'])
    candidate = _runs_with_k_values(token, weave, [CASES[0]], (1, 3, 5), (1, 3))
    assert candidate['result'] == 'pass'
    case = candidate['comparison']['cases'][0]
    assert (case['status'], case['missing'], case['changes'], case['sources_changed']) == ('unchanged', [], [], {})


def test_exhausted_search_has_depth_for_larger_k_values(weave, token):
    candidate = _runs_with_k_values(token, weave, [CASES[0]], (3,), (1, 3, 10))
    assert candidate['result'] == 'pass'


def test_installations_take_turns_with_one_worker(weave, token, clock, monkeypatch):
    monkeypatch.setitem(settings.weave_targets, 'other-inst', dict(settings.weave_targets[INSTALLATION]))
    for target in settings.weave_targets.values():
        monkeypatch.setitem(target, 'min_interval_ms', '100')
    tenant_wide = make_token(('eval:run', 'quality:admin'), installation_id=None, allowed_collections=('service',))
    create_golden_set(tenant_wide, cases=_numbered_cases(weave, 10))
    first = start_run(tenant_wide)
    second = start_run(tenant_wide, installation_id='other-inst')
    run_worker(max_steps=6)
    measured = [get_run(tenant_wide, run_id)['progress']['measured'] for run_id in (first, second)]
    assert measured == [3, 3]


def test_run_list_does_not_load_large_columns(weave, token):
    create_golden_set(token)
    completed_run(token)
    statements = []

    def record(connection, cursor, statement, *args):
        statements.append(statement)

    event.listen(engine, 'before_cursor_execute', record)
    try:
        assert len(_get(token, '/v1/eval/runs').json()['items']) == 1
    finally:
        event.remove(engine, 'before_cursor_execute', record)
    run_queries = [statement for statement in statements if 'FROM eval_runs' in statement]
    assert len(run_queries) == 1
    for column in ('comparison', 'metrics', 'versions', 'config', 'case_attempts'):
        assert f'eval_runs.{column}' not in run_queries[0]


def _cursor(*values) -> str:
    return encode_cursor(list(values))


@pytest.mark.parametrize(
    'cursor',
    [
        _cursor('2026-12-22T10:00:00+00:00', 1),
        _cursor(5, new_uuid()),
        _cursor('2026-12-22T10:00:00+00:00', None),
    ],
    ids=['numeric_id', 'numeric_time', 'null_id'],
)
def test_malformed_run_cursors_are_rejected(token, cursor):
    response = _get(token, '/v1/eval/runs', cursor=cursor)
    assert (response.status_code, response.json()['code']) == (400, 'invalid_cursor')


@pytest.mark.postgres
def test_invalid_eval_input_is_rejected_on_postgres(pg_sessions, pg_client):  # noqa: F811
    from tests.test_postgres import _token

    headers = _headers(_token(
        pg_sessions, scopes=('eval:run', 'quality:admin'), allowed_collections=('service',), installation_id=None
    ))
    assert pg_client.get('/v1/eval/runs', params={'installation_id': 'a\x00b'}, headers=headers).status_code == 422
    for moment in ('0001-01-01T00:00:00+02:00', '9999-12-31T23:00:00-02:00'):
        params = {'cursor': _cursor(moment, new_uuid())}
        assert pg_client.get('/v1/eval/runs', params=params, headers=headers).status_code == 200
    run_body = {'installation_id': INSTALLATION, 'bot_id': BOT, 'golden_set': 'service-de', 'version': 1}
    for change in ({'version': 3000000000}, {'bot_id': 'a\x00b'}, {'installation_id': 'a\x00b'}):
        assert pg_client.post('/v1/eval/runs', json={**run_body, **change}, headers=headers).status_code == 422

    golden_set = {'name': 'service-de', 'version': 1, 'cases': [CASES[0]]}
    assert pg_client.post(
        '/v1/golden-sets', json={**golden_set, 'version': 3000000000}, headers=headers
    ).status_code == 422
    for change in ({'question': 'a\x00b'}, {'labels': {'topic': 'a\x00'}}, {'required_facts': ['a\x00']}):
        body = {**golden_set, 'cases': [{**CASES[0], **change}]}
        assert pg_client.post('/v1/golden-sets', json=body, headers=headers).status_code == 422
    for path, body in (
        *(('/v1/eval/runs', {**run_body, key: 'b\ud83d'}) for key in ('bot_id', 'installation_id')),
        *(('/v1/golden-sets', {**golden_set, 'cases': [{**CASES[0], **change}]}) for change in (
            {'question': 'halbes Emoji \ud83d'}, {'labels': {'topic': 'a\ud83d'}}, {'labels': {'a\ud83d': 'b'}},
            {'required_facts': ['a\ud83d']}, {'expected_lineage_ids': ['a\ud83d']}, {'a\ud83d': 'b'},
        )),
    ):
        response = pg_client.post(
            path, content=json.dumps(body), headers={**headers, 'Content-Type': 'application/json'}
        )
        assert response.status_code == 422, body
        assert response.json()['detail'][0]['loc'][0] == 'body'
    for method in (pg_client.get, pg_client.delete):
        assert method('/v1/golden-sets/service-de/3000000000', headers=headers).status_code == 404
    for cursor in (_cursor('a\x00', 1), _cursor('a', 3000000000), _cursor('a', True)):
        assert pg_client.get('/v1/golden-sets', params={'cursor': cursor}, headers=headers).status_code == 400


def _start_pg_run(pg_sessions, pg_client) -> tuple[uuid.UUID, dict]:  # noqa: F811
    from tests.test_postgres import _token

    headers = _headers(_token(
        pg_sessions, scopes=('eval:run', 'quality:admin'), allowed_collections=('service',)
    ))
    body = {'name': 'service-de', 'version': 1, 'k_values': [1, 3], 'cases': CASES}
    assert pg_client.post('/v1/golden-sets', json=body, headers=headers).status_code == 201
    run_body = {'installation_id': INSTALLATION, 'bot_id': BOT, 'golden_set': 'service-de', 'version': 1}
    response = pg_client.post('/v1/eval/runs', json=run_body, headers=headers)
    return uuid.UUID(response.json()['run_id']), headers


@pytest.mark.postgres
@pytest.mark.parametrize('lost_connections', ['lock', 'all'])
def test_lost_target_lock_during_a_call_keeps_the_run(
    pg_sessions, pg_client, weave, monkeypatch, lost_connections,  # noqa: F811
):
    run_id, headers = _start_pg_run(pg_sessions, pg_client)
    engines = {name: create_engine(pg_sessions.kw['bind'].url) for name in ('first', 'second')}
    kill = 'SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE pid = ANY(:pids)'
    pids: list[int] = []
    listener = lambda connection, _: pids.append(connection.info.backend_pid)  # noqa: E731
    event.listen(engines['first'], 'connect', listener)
    inner_steps = []

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == '/v1/chat' and not inner_steps:
            inner_steps.append(True)
            with pg_sessions() as admin:
                locked = set(admin.scalars(text(
                    "SELECT pid FROM pg_locks WHERE locktype = 'advisory' AND pid = ANY(:pids)"
                ), {'pids': pids}))
                admin.execute(text(kill), {'pids': pids if lost_connections == 'all' else sorted(locked)})
                assert locked
            with Session(engines['second'], expire_on_commit=False, autoflush=False) as other:
                assert process_next_eval_step(other) is True
        return weave.handle(request)

    monkeypatch.setattr(eval_runner, 'transport', httpx.MockTransport(handle))
    try:
        with Session(engines['first'], expire_on_commit=False, autoflush=False) as db:
            with pytest.raises(OperationalError):
                process_next_eval_step(db)
        run = pg_client.get(f'/v1/eval/runs/{run_id}', headers=headers).json()
        assert (run['status'], run['error'], run['progress']['measured']) == ('running', None, 1)
        with pg_sessions() as db:
            while process_next_eval_step(db):
                pass
        run = pg_client.get(f'/v1/eval/runs/{run_id}', headers=headers).json()
        assert run['status'] == 'completed'
        assert [result['status'] for result in run['results']] == ['completed', 'completed']
    finally:
        for own_engine in engines.values():
            own_engine.dispose()


def test_storage_error_keeps_the_run_and_other_errors_fail_it(weave, token, monkeypatch):
    create_golden_set(token)
    run_id = start_run(token)
    for error, status in ((OperationalError('x', {}, Exception()), 'running'), (KeyError('x'), 'failed')):
        with monkeypatch.context() as patch:
            def store(*args, error=error):
                raise error

            patch.setattr(eval_runner, 'mark_benchmark_answers', store)
            if status == 'running':
                with pytest.raises(OperationalError):
                    run_worker(max_steps=1)
            else:
                run_worker(max_steps=1)
        run = get_run(token, run_id)
        assert (run['status'], run['progress']['measured']) == (status, 0)


def _delete_set(http, headers: dict, version: int = 1):
    return http.delete(f'/v1/golden-sets/service-de/{version}', headers=headers)


def test_delete_golden_set_removes_cases_runs_and_results(weave, token):
    create_golden_set(token)
    baseline = completed_run(token)
    create_golden_set(token, version=2)
    kept = completed_run(token, version=2, baseline_id=baseline['run_id'])

    assert _delete_set(client, _headers(token)).status_code == 204

    assert _get(token, '/v1/golden-sets/service-de/1').status_code == 404
    assert _get(token, f'/v1/eval/runs/{baseline["run_id"]}').status_code == 404
    after = get_run(token, kept['run_id'])
    assert after['baseline_id'] is None
    assert (after['comparison'], after['result']) == (kept['comparison'], 'pass')
    assert after['results'] == kept['results']
    run_id = uuid.UUID(kept['run_id'])
    with SessionLocal() as db:
        assert set(db.scalars(select(EvalResult.run_id))) == {run_id}
        assert set(db.scalars(select(EvalRunCollection.run_id))) == {run_id}
        assert set(db.scalars(select(GoldenSetCase.golden_set_id))) == set(db.scalars(select(GoldenSet.id)))
        assert db.scalars(select(GoldenSet.version)).all() == [2]
    assert _delete_set(client, _headers(token)).json()['code'] == 'golden_set_not_found'


def test_delete_golden_set_in_use_is_rejected(weave, token):
    create_golden_set(token)
    run_id = start_run(token)
    for expected_status in ('queued', 'running'):
        assert get_run(token, run_id)['status'] == expected_status
        response = _delete_set(client, _headers(token))
        assert (response.status_code, response.json()['code']) == (409, 'golden_set_in_use')
        run_worker(max_steps=1)
    run_worker()
    assert _delete_set(client, _headers(token)).status_code == 204


def test_delete_golden_set_requires_scope_and_tenant(weave, token):
    create_golden_set(token)
    assert _delete_set(client, _headers(make_token(('eval:run',)))).status_code == 403
    assert _delete_set(client, _headers(make_token(('quality:admin',), tenant_id='other'))).status_code == 404
    assert _get(token, '/v1/golden-sets/service-de/1').status_code == 200


def test_installation_token_does_not_delete_runs_of_other_installations(weave, token):
    other_installation = 'weave-eu-02'
    settings.weave_targets[other_installation] = settings.weave_targets[INSTALLATION]
    scopes = ('eval:run', 'quality:admin')
    tenant_wide = make_token(scopes, installation_id=None, allowed_collections=('service',))
    create_golden_set(token)
    run_ids = [completed_run(token)['run_id']]
    run_ids.append(start_run(tenant_wide, installation_id=other_installation))
    run_worker()

    response = _delete_set(client, _headers(token))
    assert (response.status_code, response.json()['code']) == (409, 'golden_set_used_elsewhere')
    assert [len(get_run(tenant_wide, run_id)['results']) for run_id in run_ids] == [len(CASES)] * 2

    assert _delete_set(client, _headers(tenant_wide)).status_code == 204
    assert [_get(tenant_wide, f'/v1/eval/runs/{run_id}').status_code for run_id in run_ids] == [404, 404]


def test_active_run_that_loses_its_baseline_is_inconclusive(weave, token):
    create_golden_set(token)
    baseline = completed_run(token)
    create_golden_set(token, version=2)
    run_id = start_run(token, version=2, baseline_id=baseline['run_id'])
    run_worker(max_steps=1)
    assert _delete_set(client, _headers(token)).status_code == 204
    run = completed_run_after(token, run_id)
    assert (run['baseline_id'], run['comparison'], run['result']) == (None, None, 'inconclusive')


@pytest.mark.postgres
def test_golden_set_deleted_while_a_run_is_created(pg_sessions, pg_client, weave):  # noqa: F811
    run_id, headers = _start_pg_run(pg_sessions, pg_client)
    assert _delete_set(pg_client, headers).status_code == 409
    with pg_sessions() as db:
        while process_next_eval_step(db):
            pass
    set_body = {'name': 'service-de', 'version': 2, 'k_values': [1, 3], 'cases': CASES}
    assert pg_client.post('/v1/golden-sets', json=set_body, headers=headers).status_code == 201
    factory_class = pg_sessions.class_

    def create_while_deleting(version: int, **extra):
        pending = [version if not extra else 1]

        def delete_first(session, *args):
            if pending and any(isinstance(item, EvalRun) for item in session.new):
                assert _delete_set(pg_client, headers, pending.pop()).status_code == 204

        event.listen(factory_class, 'before_flush', delete_first)
        try:
            body = {'installation_id': INSTALLATION, 'bot_id': BOT, 'golden_set': 'service-de', 'version': version}
            return pg_client.post('/v1/eval/runs', json={**body, **extra}, headers=headers)
        finally:
            event.remove(factory_class, 'before_flush', delete_first)

    lost_baseline = create_while_deleting(2, baseline_id=str(run_id))
    assert (lost_baseline.status_code, lost_baseline.json()['code']) == (422, 'invalid_baseline')
    lost_set = create_while_deleting(2)
    assert (lost_set.status_code, lost_set.json()['code']) == (404, 'golden_set_not_found')
    with pg_sessions() as db:
        assert db.scalars(select(EvalRun)).all() == []
        assert db.scalars(select(GoldenSetCase)).all() == []


@pytest.mark.postgres
def test_run_created_while_its_baseline_is_deleted_ends_inconclusive(pg_sessions, pg_client, weave):  # noqa: F811
    baseline_id, headers = _start_pg_run(pg_sessions, pg_client)
    with pg_sessions() as db:
        while process_next_eval_step(db):
            pass
    set_body = {'name': 'service-de', 'version': 2, 'k_values': [1, 3], 'cases': CASES}
    assert pg_client.post('/v1/golden-sets', json=set_body, headers=headers).status_code == 201
    waiting = text(
        'SELECT count(*) FROM pg_stat_activity '
        'WHERE datname = current_database() AND cardinality(pg_blocking_pids(pid)) > 0'
    )
    deleted = []
    with pg_sessions() as creator, pg_sessions() as observer:
        golden_set_id = creator.scalar(select(GoldenSet.id).where(GoldenSet.version == 2))
        run = EvalRun(
            tenant_id='demo', installation_id=INSTALLATION, bot_id=BOT, golden_set_id=golden_set_id,
            baseline_id=baseline_id, status='queued', config={'min_coverage': 0.8},
        )
        creator.add(run)
        creator.flush()
        deletion = threading.Thread(target=lambda: deleted.append(_delete_set(pg_client, headers).status_code))
        deletion.start()
        deadline = time.monotonic() + 10
        while not observer.scalar(waiting) and time.monotonic() < deadline:
            observer.rollback()
            time.sleep(0.02)
        assert deleted == []
        creator.commit()
        deletion.join(10)
        run_id = run.id
    assert deleted == [204]
    with pg_sessions() as db:
        while process_next_eval_step(db):
            pass
    finished = pg_client.get(f'/v1/eval/runs/{run_id}', headers=headers).json()
    assert (finished['status'], finished['baseline_id'], finished['result']) == ('completed', None, 'inconclusive')
