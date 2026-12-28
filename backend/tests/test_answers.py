import base64
import json
import logging
import secrets
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import event

from app.core.auth import issue_token
from app.core.config import settings
from app.core.db import SessionLocal, engine
from app.models.models import AnswerCheck
from app.services.projection import mark_benchmark_answers
from tests.conftest import INSTALLATION, TENANT, client, drain_jobs, load_fixture, make_token, new_uuid, post_event
from tests.test_analytics import completed_event, failed_event, feedback_event, ingest
from tests.test_postgres import pg_client, pg_sessions  # noqa: F401


def reader(scopes=('answers:read',), *, allowed_collections=('service',), installation_id=INSTALLATION) -> str:
    return make_token(scopes, installation_id=installation_id, allowed_collections=allowed_collections)


def get(token: str, path: str, **params):
    return client.get(path, params=params, headers={'Authorization': f'Bearer {token}'})


def list_ids(token: str, **params) -> list[str]:
    response = get(token, '/v1/answers', **params)
    assert response.status_code == 200, response.text
    return [item['answer_id'] for item in response.json()['items']]


def content_event(answer_id: str) -> dict:
    envelope = completed_event(answer_id=answer_id)
    envelope['profile'] = 'full'
    envelope['data']['content'] = {
        'question': 'Wie ändere ich meine Lieferadresse?',
        'answer': 'Im Kundenkonto unter Adressen.',
        'passages': [{'citation_id': 'c-3', 'source_job_id': 'job-42', 'text': 'Adressen im Kundenkonto'}],
    }
    return envelope


def test_list_is_paginated_newest_first(writer_token):
    ids = [new_uuid() for _ in range(5)]
    ingest(
        writer_token,
        *(completed_event(answer_id=answer_id, occurred_at=f'2026-12-0{index + 1}T10:00:00Z')
          for index, answer_id in enumerate(ids)),
    )
    token = reader()
    seen: list[str] = []
    cursor = None
    pages = 0
    while True:
        params = {'limit': 2, **({'cursor': cursor} if cursor else {})}
        response = get(token, '/v1/answers', **params)
        assert response.status_code == 200, response.text
        body = response.json()
        seen.extend(item['answer_id'] for item in body['items'])
        pages += 1
        cursor = body['next_cursor']
        if cursor is None:
            break
    assert pages == 3
    assert seen == list(reversed(ids))


def test_list_cursor_handles_equal_timestamps(writer_token):
    ids = [new_uuid() for _ in range(4)]
    ingest(writer_token, *(completed_event(answer_id=answer_id) for answer_id in ids))
    token = reader()
    first = get(token, '/v1/answers', limit=3).json()
    second = get(token, '/v1/answers', limit=3, cursor=first['next_cursor']).json()
    collected = [item['answer_id'] for item in first['items'] + second['items']]
    assert sorted(collected) == sorted(ids) and len(set(collected)) == 4
    assert second['next_cursor'] is None


def test_list_filters(writer_token):
    early, late, other_bot, hr = new_uuid(), new_uuid(), new_uuid(), new_uuid()
    ingest(
        writer_token,
        completed_event(answer_id=early, occurred_at='2026-12-01T10:00:00Z', metadata={'document_type': 'faq'}),
        completed_event(answer_id=late, occurred_at='2026-12-05T10:00:00Z', metadata={'document_type': 'manual'}),
        completed_event(answer_id=other_bot, occurred_at='2026-12-03T10:00:00Z', bot_id='other-bot',
                        metadata={'language': 'de'}),
        completed_event(answer_id=hr, occurred_at='2026-12-03T10:00:00Z', collection_scope=('service', 'hr'),
                        metadata={'language': 'de'}),
    )
    token = reader(allowed_collections=('service', 'hr'))
    assert list_ids(token, **{'from': '2026-12-05T00:00:00Z'}) == [late]
    assert list_ids(token, to='2026-12-02T00:00:00Z') == [early]
    assert list_ids(token, bot_id='other-bot') == [other_bot]
    assert list_ids(token, collection='hr') == [hr]
    assert list_ids(token, metadata_key='document_type', metadata_value='faq') == [early]
    assert set(list_ids(token, metadata_key='document_type')) == {early, late}
    assert list_ids(token, installation_id=INSTALLATION, bot_id='other-bot') == [other_bot]


def test_list_filters_by_outcome_and_rating(writer_token):
    helpful, wrong, outdated, no_context, clarify, failed = (new_uuid() for _ in range(6))
    hidden = new_uuid()
    ingest(
        writer_token,
        completed_event(answer_id=helpful, occurred_at='2026-12-01T10:00:00Z'),
        completed_event(answer_id=wrong, occurred_at='2026-12-02T10:00:00Z'),
        completed_event(answer_id=outdated, occurred_at='2026-12-03T10:00:00Z'),
        completed_event(answer_id=no_context, occurred_at='2026-12-04T10:00:00Z', outcome='no_context'),
        completed_event(answer_id=clarify, occurred_at='2026-12-05T10:00:00Z', outcome='clarify'),
        failed_event(answer_id=failed, occurred_at='2026-12-06T10:00:00Z'),
        completed_event(answer_id=hidden, occurred_at='2026-12-07T10:00:00Z', outcome='no_context',
                        collection_scope=('service', 'hr')),
        feedback_event(helpful, rating='helpful', occurred_at='2026-12-08T10:00:00Z'),
        feedback_event(wrong, rating='wrong', occurred_at='2026-12-08T10:00:00Z'),
        feedback_event(outdated, rating='outdated', occurred_at='2026-12-08T10:00:00Z'),
        feedback_event(no_context, rating='wrong', occurred_at='2026-12-08T10:00:00Z'),
    )
    token = reader()
    assert list_ids(token, outcome='no_context') == [no_context]
    assert list_ids(token, outcome='clarify') == [clarify]
    assert list_ids(token, outcome='answered') == [outdated, wrong, helpful]
    assert list_ids(token, rating='helpful') == [helpful]
    assert list_ids(token, rating='wrong') == [no_context, wrong]
    assert list_ids(token, rating='negative') == [no_context, outdated, wrong]
    assert list_ids(token, outcome='answered', rating='negative') == [outdated, wrong]
    assert list_ids(token, rating='negative', to='2026-12-03T00:00:00Z') == [wrong]

    first = get(token, '/v1/answers', rating='negative', limit=2).json()
    second = get(token, '/v1/answers', rating='negative', limit=2, cursor=first['next_cursor']).json()
    assert [item['answer_id'] for item in first['items'] + second['items']] == [no_context, outdated, wrong]
    assert second['next_cursor'] is None


@pytest.mark.parametrize('params', [{'outcome': 'missing'}, {'rating': 'missing'}])
def test_list_rejects_unknown_outcome_and_rating(params):
    assert get(reader(), '/v1/answers', **params).status_code == 422


def test_metadata_filter_is_paginated(writer_token):
    matching = []
    envelopes = []
    for day in range(1, 8):
        answer_id = new_uuid()
        tagged = day % 3 == 0
        if tagged:
            matching.append(answer_id)
        envelopes.append(completed_event(
            answer_id=answer_id,
            occurred_at=f'2026-12-0{day}T10:00:00Z',
            metadata={'document_type': 'faq' if tagged else 'manual'},
        ))
    ingest(writer_token, *envelopes)
    token = reader()
    first = get(token, '/v1/answers', limit=1, metadata_key='document_type', metadata_value='faq').json()
    assert [item['answer_id'] for item in first['items']] == [matching[1]]
    second = get(token, '/v1/answers', limit=1, metadata_key='document_type', metadata_value='faq',
                 cursor=first['next_cursor']).json()
    assert [item['answer_id'] for item in second['items']] == [matching[0]]
    assert second['next_cursor'] is None


def test_metadata_filter_reads_only_matching_answers(writer_token):
    ingest(writer_token, *(completed_event(metadata={'document_type': 'faq'}) for _ in range(3)))
    token = reader()
    statements: list[str] = []

    def record(connection, cursor, statement, *_):
        statements.append(statement)

    event.listen(engine, 'before_cursor_execute', record)
    try:
        assert list_ids(token, metadata_key='document_type', metadata_value='unknown') == []
    finally:
        event.remove(engine, 'before_cursor_execute', record)
    assert sum('FROM answers' in statement for statement in statements) == 1
    assert not any('answer_sources' in statement for statement in statements)


def test_list_scope_separates_production_and_benchmark_answers(writer_token):
    production, marked_later, benchmark_id = new_uuid(), new_uuid(), new_uuid()
    benchmark = load_fixture('benchmark_answer')
    benchmark.update(event_id=new_uuid(), answer_id=benchmark_id, occurred_at='2026-12-03T10:00:00Z')
    ingest(
        writer_token,
        completed_event(answer_id=production, occurred_at='2026-12-01T10:00:00Z'),
        completed_event(answer_id=marked_later, occurred_at='2026-12-02T10:00:00Z'),
        benchmark,
    )
    with SessionLocal() as db:
        assert mark_benchmark_answers(db, TENANT, INSTALLATION, [uuid.UUID(marked_later)]) == 1
        db.commit()
    token = reader()
    assert list_ids(token) == list_ids(token, scope='all') == [benchmark_id, marked_later, production]
    assert list_ids(token, scope='production') == [production]
    assert list_ids(token, scope='benchmark') == [benchmark_id, marked_later]
    assert get(token, '/v1/answers', scope='other').status_code == 422


def test_unauthorized_collections_are_invisible_in_list_and_detail(writer_token):
    visible, mixed, foreign = new_uuid(), new_uuid(), new_uuid()
    ingest(
        writer_token,
        completed_event(answer_id=visible, collection_scope=('service',)),
        completed_event(answer_id=mixed, collection_scope=('service', 'hr')),
        completed_event(answer_id=foreign, collection_scope=('hr',)),
    )
    token = reader(allowed_collections=('service',))
    assert list_ids(token) == [visible]
    assert list_ids(token, collection='hr') == []
    assert get(token, f'/v1/answers/{visible}').status_code == 200
    for hidden in (mixed, foreign):
        response = get(token, f'/v1/answers/{hidden}')
        assert response.status_code == 404 and response.json()['code'] == 'not_found'
    assert list_ids(reader(allowed_collections=())) == []
    assert get(reader(allowed_collections=()), f'/v1/answers/{visible}').status_code == 404
    other_tenant = make_token(('answers:read',), tenant_id='other', installation_id=INSTALLATION,
                              allowed_collections=('service',))
    assert list_ids(other_tenant) == []


def test_answers_without_a_collection_need_the_none_right(writer_token):
    attributed, unattributed = new_uuid(), new_uuid()
    ingest(
        writer_token,
        completed_event(answer_id=attributed, occurred_at='2026-12-01T10:00:00Z'),
        completed_event(answer_id=unattributed, occurred_at='2026-12-02T10:00:00Z', collection_scope=()),
    )
    allowed = reader(allowed_collections=('service', '__none__'))
    assert list_ids(allowed) == [unattributed, attributed]
    assert list_ids(allowed, collection='__none__') == [unattributed]
    assert get(allowed, f'/v1/answers/{unattributed}').json()['collection_scope'] == ['__none__']

    denied = reader(allowed_collections=('service',))
    assert list_ids(denied) == [attributed]
    assert list_ids(denied, collection='__none__') == []
    assert get(denied, f'/v1/answers/{unattributed}').status_code == 404


def test_list_rejects_bad_requests():
    token = reader()
    response = get(token, '/v1/answers', cursor='not-a-cursor')
    assert response.status_code == 400 and response.json()['code'] == 'invalid_cursor'
    response = get(reader(installation_id='weave-eu-02'), '/v1/answers', installation_id=INSTALLATION)
    assert response.status_code == 403 and response.json()['code'] == 'installation_forbidden'
    assert get(token, '/v1/answers', limit=0).status_code == 422
    response = get(reader(installation_id=None), '/v1/answers', installation_id='a\x00b')
    assert response.status_code == 422 and response.json()['code'] == 'invalid_filter'
    response = get(reader(installation_id=None), f'/v1/answers/{new_uuid()}', installation_id='a\x00b')
    assert response.status_code == 422 and response.json()['code'] == 'invalid_filter'
    for params in ({'from': '0001-01-01T00:00:00+02:00'}, {'to': '9999-12-31T23:00:00-02:00'}):
        response = get(token, '/v1/answers', **params)
        assert response.status_code == 422 and response.json()['code'] == 'invalid_range'


@pytest.mark.parametrize(
    'position',
    [
        ['2026-12-01T10:00:00Z', 1],
        ['0001-01-01T00:00:00+02:00', '00000000-0000-0000-0000-000000000000'],
        [1, '00000000-0000-0000-0000-000000000000'],
        ['2026-12-01T10:00:00Z'],
        None,
    ],
)
def test_malformed_cursors_are_rejected(position):
    cursor = base64.urlsafe_b64encode(json.dumps(position).encode()).decode().rstrip('=')
    response = get(reader(), '/v1/answers', cursor=cursor)
    assert (response.status_code, response.json()['code']) == (400, 'invalid_cursor')
    assert get(reader(scopes=('analytics:read',)), '/v1/answers').status_code == 403


def test_detail_shows_sources_feedback_and_checks(writer_token):
    answer_id = new_uuid()
    ingest(
        writer_token,
        completed_event(answer_id=answer_id),
        feedback_event(answer_id, revision=1, rating='helpful', occurred_at='2026-12-01T12:00:00Z'),
        feedback_event(answer_id, revision=2, rating='outdated', occurred_at='2026-12-01T12:05:00Z'),
    )
    with SessionLocal() as db:
        db.add(AnswerCheck(
            tenant_id=TENANT,
            installation_id=INSTALLATION,
            answer_id=uuid.UUID(answer_id),
            method='evidence',
            method_version='1',
            sample_kind='random',
            status='done',
            result={'supported': 1},
            reason='claim supported',
            created_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
        ))
        db.commit()

    response = get(reader(), f'/v1/answers/{answer_id}')
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail['answer_id'] == answer_id and detail['status'] == 'completed'
    assert detail['occurred_at'] == '2026-12-01T10:00:00Z'
    assert detail['retrieval'] == {'result_count': 1, 'scorer': 'reranker-a'}
    assert detail['sources'] == [{
        'position': 0,
        'lineage_id': 'line-17',
        'source_job_id': 'job-42',
        'document_version': '3',
        'citation_id': 'c-3',
        'collection': 'service',
        'rank': 1,
        'score_type': 'rerank',
        'score': 0.91,
        'used': True,
        'cited': True,
        'metadata': {'document_type': 'faq', 'tags': ['premium']},
    }]
    assert detail['feedback']['rating'] == 'outdated' and detail['feedback']['revision'] == 2
    assert [(row['revision'], row['rating'], row['state']) for row in detail['feedback']['history']] == [
        (1, 'helpful', 'attached'),
        (2, 'outdated', 'attached'),
    ]
    assert detail['check_status'] == 'done'
    assert detail['checks'][0]['method'] == 'evidence'
    assert 'result' not in detail['checks'][0] and 'reason' not in detail['checks'][0]
    assert detail['content'] is None


def test_detail_shows_bot_version_and_token_usage(writer_token):
    answer_id, unknown_id = new_uuid(), new_uuid()
    ingest(
        writer_token,
        completed_event(answer_id=answer_id, input_tokens=812, output_tokens=95, bot_version='cfg-0123456789abcdef'),
        completed_event(answer_id=unknown_id),
    )
    detail = get(reader(), f'/v1/answers/{answer_id}').json()
    assert detail['bot_version'] == 'cfg-0123456789abcdef'
    assert (detail['input_tokens'], detail['output_tokens']) == (812, 95)
    unknown = get(reader(), f'/v1/answers/{unknown_id}').json()
    assert (unknown['bot_version'], unknown['input_tokens'], unknown['output_tokens']) == (None, None, None)


def test_detail_of_failed_answer(writer_token):
    answer_id = new_uuid()
    ingest(writer_token, failed_event(answer_id=answer_id))
    detail = get(reader(), f'/v1/answers/{answer_id}').json()
    assert (detail['status'], detail['error_code'], detail['stage']) == ('failed', 'timeout', 'generation')
    assert (detail['bot_version'], detail['input_tokens'], detail['output_tokens']) == (None, None, None)
    assert detail['sources'] == [] and detail['checks'] == [] and detail['check_status'] is None


def test_detail_not_found():
    assert get(reader(), f'/v1/answers/{new_uuid()}').status_code == 404
    assert get(reader(), '/v1/answers/not-a-uuid').status_code == 422


def test_content_requires_content_scope(writer_token):
    answer_id = new_uuid()
    ingest(writer_token, content_event(answer_id))
    response = get(reader(), f'/v1/answers/{answer_id}', include_content='true')
    assert response.status_code == 403 and response.json()['code'] == 'content_scope_required'
    assert get(reader(scopes=('content:read',)), f'/v1/answers/{answer_id}', include_content='true').status_code == 403


def test_content_is_returned_and_access_is_logged(writer_token, caplog):
    answer_id = new_uuid()
    feedback = feedback_event(answer_id, occurred_at='2026-12-01T12:00:00Z')
    feedback['profile'] = 'full'
    feedback['data']['content'] = {'feedback_text': 'Hat geholfen'}
    ingest(writer_token, content_event(answer_id), feedback)
    token = reader(scopes=('answers:read', 'content:read'))

    with caplog.at_level(logging.INFO, logger='app.api.answers'):
        response = get(token, f'/v1/answers/{answer_id}', include_content='true')
    assert response.status_code == 200, response.text
    assert response.json()['content'] == {
        'question': 'Wie ändere ich meine Lieferadresse?',
        'answer': 'Im Kundenkonto unter Adressen.',
        'passages': [{'citation_id': 'c-3', 'source_job_id': 'job-42', 'text': 'Adressen im Kundenkonto'}],
        'feedback_text': {'1': 'Hat geholfen'},
    }
    records = [record for record in caplog.records if record.name == 'app.api.answers']
    assert len(records) == 1
    message = records[0].getMessage()
    assert answer_id in message and 'kinds=answer,feedback_text,passages,question' in message
    assert 'Lieferadresse' not in message

    caplog.clear()
    with caplog.at_level(logging.INFO, logger='app.api.answers'):
        assert get(token, f'/v1/answers/{answer_id}').json()['content'] is None
    assert not [record for record in caplog.records if record.name == 'app.api.answers']


def test_undecryptable_content_is_omitted(writer_token, monkeypatch, caplog):
    answer_id = new_uuid()
    ingest(writer_token, content_event(answer_id))
    monkeypatch.setattr(settings, 'secret_key', secrets.token_hex(32))
    feedback = feedback_event(answer_id, occurred_at='2026-12-01T12:00:00Z')
    feedback['profile'] = 'full'
    feedback['data']['content'] = {'feedback_text': 'Hat geholfen'}
    ingest(writer_token, feedback)
    with caplog.at_level(logging.ERROR, logger='app.api.answers'):
        response = get(
            reader(scopes=('answers:read', 'content:read')), f'/v1/answers/{answer_id}', include_content='true'
        )
    assert response.status_code == 200, response.text
    assert response.json()['content'] == {'feedback_text': {'1': 'Hat geholfen'}}
    messages = [record.getMessage() for record in caplog.records if record.name == 'app.api.answers']
    assert len(messages) == 3 and all(answer_id in message for message in messages)


def test_erased_content_is_not_returned(writer_token):
    answer_id = new_uuid()
    erasure = load_fixture('erasure_requested')
    erasure.update(event_id=new_uuid(), answer_id=answer_id, occurred_at='2026-12-02T10:00:00Z')
    erasure['data'] = {'scope': 'content'}
    ingest(writer_token, content_event(answer_id), erasure)
    token = reader(scopes=('answers:read', 'content:read'))
    detail = get(token, f'/v1/answers/{answer_id}', include_content='true').json()
    assert detail['content'] == {}
    assert detail['content_erased_at'] is not None


def request_erasure(writer: str, answer_id: str, scope: str) -> None:
    erasure = load_fixture('erasure_requested')
    erasure.update(event_id=new_uuid(), answer_id=answer_id, occurred_at='2026-12-02T10:00:00Z')
    erasure['data'] = {'scope': scope}
    response = post_event(client, writer, erasure)
    assert response.status_code == 202 and response.json()['status'] == 'accepted'


def test_acknowledged_erasure_hides_the_answer_before_it_is_processed(writer_token):
    erased, kept, elsewhere = new_uuid(), new_uuid(), new_uuid()
    other_writer = make_token(installation_id='weave-eu-02')
    other = completed_event(answer_id=elsewhere, occurred_at='2026-12-01T09:00:00Z')
    other['installation_id'] = 'weave-eu-02'
    ingest(other_writer, other)
    ingest(writer_token, *(completed_event(answer_id=answer_id) for answer_id in (erased, kept, elsewhere)))
    request_erasure(writer_token, erased, 'all')
    request_erasure(writer_token, elsewhere, 'all')
    token = reader(installation_id=None)
    assert list_ids(token) == [kept, elsewhere]
    assert get(token, f'/v1/answers/{erased}').status_code == 404
    assert get(token, f'/v1/answers/{elsewhere}').json()['installation_id'] == 'weave-eu-02'


def test_acknowledged_content_erasure_hides_the_content_before_it_is_processed(writer_token):
    answer_id = new_uuid()
    ingest(writer_token, content_event(answer_id))
    with SessionLocal() as db:
        db.add(AnswerCheck(
            tenant_id=TENANT, installation_id=INSTALLATION, answer_id=uuid.UUID(answer_id), method='evidence',
            method_version='1', sample_kind='random', status='done', result={'supported': 1}, reason='claim supported',
        ))
        db.commit()
    token = reader(scopes=('answers:read', 'content:read'))
    before = get(token, f'/v1/answers/{answer_id}', include_content='true').json()
    assert before['content'] and before['checks'][0]['reason'] == 'claim supported'

    request_erasure(writer_token, answer_id, 'content')
    detail = get(token, f'/v1/answers/{answer_id}', include_content='true').json()
    assert detail['content'] == {} and detail['content_erased_at'] is not None
    assert 'result' not in detail['checks'][0] and 'reason' not in detail['checks'][0]
    assert list_ids(token) == [answer_id]


def test_tenant_wide_reader_needs_installation_for_ambiguous_answer(writer_token):
    answer_id = new_uuid()
    other_writer = make_token(installation_id='weave-eu-02')
    ingest(writer_token, completed_event(answer_id=answer_id))
    other = completed_event(answer_id=answer_id)
    other['installation_id'] = 'weave-eu-02'
    ingest(other_writer, other)
    token = reader(installation_id=None)
    response = get(token, f'/v1/answers/{answer_id}')
    assert response.status_code == 409 and response.json()['code'] == 'installation_required'
    detail = get(token, f'/v1/answers/{answer_id}', installation_id='weave-eu-02').json()
    assert detail['installation_id'] == 'weave-eu-02'
    assert len(list_ids(token)) == 2


@pytest.mark.postgres
def test_reader_queries_on_postgres(pg_client, pg_sessions, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, 'min_group_size', 1)

    def token(scopes, allowed_collections=()):
        with pg_sessions() as db:
            _, raw = issue_token(db, label='test', tenant_id=TENANT, installation_id=INSTALLATION, scopes=scopes,
                                 allowed_collections=allowed_collections)
            db.commit()
        return raw

    writer = token(('events:write',))
    visible = [new_uuid() for _ in range(3)]
    hidden = new_uuid()
    envelopes = [completed_event(answer_id=answer_id, metadata={'document_type': 'faq'}) for answer_id in visible]
    envelopes.append(completed_event(answer_id=hidden, collection_scope=('service', 'hr')))
    for envelope in envelopes:
        assert post_event(pg_client, writer, envelope).status_code == 202
    drain_jobs(pg_sessions)

    headers = {'Authorization': f'Bearer {token(("answers:read", "analytics:read"), ("service",))}'}
    seen: list[str] = []
    cursor = None
    while True:
        params = {'limit': 2, 'metadata_key': 'document_type', **({'cursor': cursor} if cursor else {})}
        body = pg_client.get('/v1/answers', params=params, headers=headers).json()
        seen.extend(item['answer_id'] for item in body['items'])
        cursor = body['next_cursor']
        if cursor is None:
            break
    assert sorted(seen) == sorted(visible)
    assert pg_client.get(f'/v1/answers/{hidden}', headers=headers).status_code == 404
    report = pg_client.get('/v1/analytics/summary', params={'group_by': 'collection'}, headers=headers).json()
    assert report['requests'] == 3 and [group['value'] for group in report['groups']] == ['service']
