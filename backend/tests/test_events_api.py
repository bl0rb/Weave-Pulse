import asyncio
import inspect
import json
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from psycopg.errors import InternalError_, ReadOnlySqlTransaction
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import InternalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.db import SessionLocal, get_db
from app.main import app
from app.models.models import ApiToken, ErasureMarker, EventInbox, ProcessingJob
from tests.conftest import (
    client,
    fixture_names,
    load_fixture,
    make_token,
    new_uuid,
    otlp_request,
    parse_logs_response,
    post_event,
    post_logs,
)
from tests.test_contract import INVALID_CODES


def _count(model) -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(model))


@pytest.mark.parametrize('name', fixture_names('valid'))
def test_valid_fixture_is_accepted_then_duplicate(writer_token, name):
    envelope = load_fixture(name)

    first = post_event(client, writer_token, envelope)
    assert first.status_code == 202, first.text
    assert first.json() == {'event_id': envelope['event_id'], 'status': 'accepted'}

    replay = post_event(client, writer_token, envelope)
    assert replay.status_code == 200
    assert replay.json() == {'event_id': envelope['event_id'], 'status': 'duplicate'}
    assert _count(EventInbox) == 1
    assert _count(ProcessingJob) == 1


def test_replay_with_reordered_keys_is_duplicate(writer_token):
    envelope = load_fixture('answer_completed')
    assert post_event(client, writer_token, envelope).status_code == 202
    reordered = dict(reversed(list(envelope.items())))
    response = post_event(client, writer_token, reordered)
    assert response.status_code == 200
    assert response.json()['status'] == 'duplicate'


@pytest.mark.parametrize('name', fixture_names('invalid'))
def test_invalid_fixture_is_rejected(writer_token, name):
    response = post_event(client, writer_token, load_fixture(name, 'invalid'))
    assert response.status_code == 422
    assert response.json()['code'] == INVALID_CODES[name]
    assert _count(EventInbox) == 0


def test_conflicting_content_with_same_event_id_is_409(writer_token):
    envelope = load_fixture('answer_completed')
    assert post_event(client, writer_token, envelope).status_code == 202
    changed = json.loads(json.dumps(envelope))
    changed['data']['outcome'] = 'refused'
    response = post_event(client, writer_token, changed)
    assert response.status_code == 409
    assert response.json()['code'] == 'conflict'
    assert _count(EventInbox) == 1


@pytest.mark.parametrize('field, value', [('tenant_id', 'other'), ('installation_id', 'weave-us-02')])
def test_wrong_tenant_or_installation_is_422(writer_token, field, value):
    envelope = load_fixture('answer_completed')
    envelope[field] = value
    response = post_event(client, writer_token, envelope)
    assert response.status_code == 422
    assert response.json()['code'] == 'tenant_mismatch'
    assert _count(EventInbox) == 0


def test_same_event_id_of_other_installation_is_independent():
    envelope = load_fixture('answer_completed')
    first = make_token()
    second = make_token(installation_id='weave-us-02')
    assert post_event(client, first, envelope).status_code == 202
    envelope['installation_id'] = 'weave-us-02'
    assert post_event(client, second, envelope).status_code == 202
    assert _count(EventInbox) == 2


def test_invalid_json_is_400(writer_token):
    response = post_event(client, writer_token, b'{"event_id": ', idempotency_key=new_uuid())
    assert response.status_code == 400
    assert response.json()['code'] == 'invalid_json'


def test_nan_is_400(writer_token):
    response = post_event(client, writer_token, b'{"event_id": NaN}', idempotency_key=new_uuid())
    assert response.status_code == 400


def test_non_object_is_400(writer_token):
    response = post_event(client, writer_token, b'[1, 2]', idempotency_key=new_uuid())
    assert response.status_code == 400
    assert response.json()['code'] == 'invalid_envelope'


def test_missing_idempotency_key_is_400(writer_token):
    envelope = load_fixture('answer_completed')
    response = client.post(
        '/v1/events', content=json.dumps(envelope),
        headers={'Authorization': f'Bearer {writer_token}', 'Content-Type': 'application/json'},
    )
    assert response.status_code == 400
    assert response.json()['code'] == 'missing_idempotency_key'


def test_idempotency_key_must_equal_event_id(writer_token):
    response = post_event(client, writer_token, load_fixture('answer_completed'), idempotency_key=new_uuid())
    assert response.status_code == 400
    assert response.json()['code'] == 'idempotency_key_mismatch'


def test_wrong_content_type_is_415(writer_token):
    envelope = load_fixture('answer_completed')
    response = post_event(client, writer_token, envelope, headers={'Content-Type': 'text/plain'})
    assert response.status_code == 415


def test_charset_parameter_is_accepted(writer_token):
    envelope = load_fixture('answer_completed')
    response = post_event(client, writer_token, envelope, headers={'Content-Type': 'application/json; charset=utf-8'})
    assert response.status_code == 202


def test_event_over_size_limit_is_413(writer_token):
    envelope = load_fixture('answer_completed')
    envelope['padding'] = 'x' * settings.event_max_bytes
    response = post_event(client, writer_token, envelope)
    assert response.status_code == 413
    assert _count(EventInbox) == 0


def test_missing_credential_is_401():
    envelope = load_fixture('answer_completed')
    response = client.post('/v1/events', content=json.dumps(envelope), headers={'Content-Type': 'application/json'})
    assert response.status_code == 401


def test_unknown_credential_is_401():
    assert post_event(client, 'pulse_unknown', load_fixture('answer_completed')).status_code == 401


def test_reader_scope_is_403():
    token = make_token(('analytics:read',), installation_id=None)
    assert post_event(client, token, load_fixture('answer_completed')).status_code == 403


def test_expired_and_revoked_tokens_are_401(writer_token):
    with SessionLocal() as db:
        token = db.scalar(select(ApiToken))
        token.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
    assert post_event(client, writer_token, load_fixture('answer_completed')).status_code == 401

    revoked = make_token()
    with SessionLocal() as db:
        for token in db.scalars(select(ApiToken)):
            token.revoked_at = datetime.now(timezone.utc)
        db.commit()
    assert post_event(client, revoked, load_fixture('answer_completed')).status_code == 401


def test_erasure_writes_marker_at_receipt_and_suppresses_later_events(writer_token):
    erasure = load_fixture('erasure_requested')
    assert post_event(client, writer_token, erasure).status_code == 202
    with SessionLocal() as db:
        marker = db.scalar(select(ErasureMarker))
        assert (marker.scope, str(marker.answer_id)) == ('all', erasure['answer_id'])
        assert marker.applied_at is None

    for name in ('answer_completed', 'feedback_upserted', 'feedback_deleted'):
        response = post_event(client, writer_token, load_fixture(name))
        assert response.status_code == 200
        assert response.json()['status'] == 'suppressed'
    assert _count(EventInbox) == 1

    assert post_event(client, writer_token, erasure).json()['status'] == 'duplicate'


def test_suppressed_ignores_content_comparison(writer_token):
    assert post_event(client, writer_token, load_fixture('answer_completed')).status_code == 202
    assert post_event(client, writer_token, load_fixture('erasure_requested')).status_code == 202
    changed = load_fixture('answer_completed')
    changed['data']['outcome'] = 'refused'
    response = post_event(client, writer_token, changed)
    assert response.status_code == 200
    assert response.json()['status'] == 'suppressed'


def test_health():
    response = client.get('/health')
    assert response.status_code == 200
    assert response.json()['status'] == 'healthy'



@pytest.fixture
def unreachable_storage():
    unreachable = create_engine(
        'postgresql+psycopg://pulse:pulse@127.0.0.1:1/pulse', connect_args={'connect_timeout': 1}
    )
    factory = sessionmaker(bind=unreachable)

    def override():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.pop(get_db, None)
        unreachable.dispose()


def test_liveness_does_not_depend_on_storage(unreachable_storage):
    assert unreachable_storage.get('/health').status_code == 503
    response = unreachable_storage.get('/live')
    assert response.status_code == 200
    assert response.json()['status'] == 'healthy'
    endpoint = next(route.endpoint for route in app.routes if getattr(route, 'path', None) == '/live')
    assert inspect.iscoroutinefunction(endpoint)


def test_storage_outage_during_authentication_is_503(unreachable_storage):
    envelope = load_fixture('answer_completed')
    responses = [
        post_event(unreachable_storage, 'pulse_any', envelope),
        post_logs(unreachable_storage, 'pulse_any', otlp_request([envelope])),
        unreachable_storage.get('/v1/analytics/summary', headers={'Authorization': 'Bearer pulse_any'}),
    ]
    for response in responses:
        assert response.status_code == 503, response.text
        assert response.headers['retry-after'] == '5'
        assert response.json()['code'] == 'unavailable'


def test_exhausted_connection_pool_is_503():
    def exhausted():
        raise PoolTimeoutError('QueuePool limit reached')
        yield

    app.dependency_overrides[get_db] = exhausted
    try:
        http = TestClient(app, raise_server_exceptions=False)
        response = post_event(http, 'pulse_any', load_fixture('answer_completed'))
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert response.status_code == 503
    assert response.headers['retry-after'] == '5'


@pytest.mark.parametrize('cause, status', [(ReadOnlySqlTransaction, 503), (InternalError_, 500)])
def test_only_a_read_only_database_is_reported_as_unavailable(writer_token, monkeypatch, cause, status):
    def refuse(*args, **kwargs):
        raise InternalError('INSERT', {}, cause('refused'))

    monkeypatch.setattr('app.api.events.ingest_event', refuse)
    monkeypatch.setattr('app.api.otlp.ingest_event', refuse)
    http = TestClient(app, raise_server_exceptions=False)
    envelope = load_fixture('answer_completed')
    for response in (post_event(http, writer_token, envelope), post_logs(http, writer_token, otlp_request([envelope]))):
        assert response.status_code == status
        assert response.headers.get('retry-after') == ('5' if status == 503 else None)


def _fresh_completed() -> dict:
    envelope = load_fixture('answer_completed')
    envelope.update(event_id=new_uuid(), answer_id=new_uuid())
    return envelope


def test_out_of_range_float_is_400(writer_token):
    envelope = _fresh_completed()
    body = json.dumps(envelope).replace('"score": 0.91', '"score": 1e400').encode()
    assert b'1e400' in body
    response = post_event(client, writer_token, body, idempotency_key=envelope['event_id'])
    assert (response.status_code, response.json()['code']) == (400, 'invalid_json')


def test_deeply_nested_json_is_400(writer_token):
    body = b'[' * 120_000 + b']' * 120_000
    response = post_event(client, writer_token, body, idempotency_key=new_uuid())
    assert (response.status_code, response.json()['code']) == (400, 'invalid_json')


@pytest.mark.parametrize(
    ('path', 'value'),
    [
        (('data', 'sources', 0, 'rank'), 2**31),
        (('data', 'retrieval', 'result_count'), 2**31),
        (('data', 'duration_ms'), 2**63),
        (('data', 'ttft_ms'), 2**63),
        (('schema_version',), '1.' + '0' * 20),
        (('data', 'sources', 0, 'score'), 10**309),
        (('data', 'sources', 0, 'score'), -(10**309)),
    ],
)
def test_values_beyond_storage_range_are_422(writer_token, path, value):
    envelope = _fresh_completed()
    target = envelope
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    response = post_event(client, writer_token, envelope)
    assert (response.status_code, response.json()['code']) == (422, 'schema_invalid'), response.text
    assert _count(EventInbox) == 0


def _nested(depth: int) -> list:
    value: list = []
    for _ in range(depth - 1):
        value = [value]
    return value


@pytest.mark.parametrize(
    ('path', 'value'),
    [
        (('data', 'bot_id'), 'a\x00b'),
        (('data', 'sources', 0, 'metadata'), {'tags': ['a\x00b']}),
        (('data', 'unknown'), {'a\x00b': 1}),
        (('data', 'unknown'), _nested(500)),
        (('collection_scope',), _nested(500)),
        (('event_id',), '4f1c4ad6-3a10-4d0e-9f86-0a9a3f8f7c11\n'),
        (('answer_id',), '857f90ed-11df-45a3-bdb7-2e961106d318\n'),
        (('trace_id',), 'a' * 32 + '\n'),
        (('occurred_at',), '2026-12-21T10:30:00Z\n'),
        (('schema_version',), '1.0\n'),
    ],
)
def test_values_the_storage_cannot_take_are_422(writer_token, path, value):
    envelope = _fresh_completed()
    target = envelope
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    record = parse_logs_response(post_logs(client, writer_token, otlp_request([envelope], times=[0]))).partial_success
    assert record.rejected_log_records == 1 and 'schema_invalid' in record.error_message
    if path != ('event_id',):
        response = post_event(client, writer_token, envelope)
        assert (response.status_code, response.json()['code']) == (422, 'schema_invalid'), response.text
    assert _count(EventInbox) == 0


def test_mixed_collection_scope_is_rejected_quickly(writer_token):
    envelope = _fresh_completed()
    envelope['collection_scope'] = [index if index % 2 else str(index) for index in range(30_000)]
    started = time.monotonic()
    response = post_event(client, writer_token, envelope)
    assert (response.status_code, response.json()['code']) == (422, 'schema_invalid')
    assert time.monotonic() - started < 5


def test_moderate_nesting_of_unknown_fields_is_accepted(writer_token):
    envelope = _fresh_completed()
    envelope['data']['unknown'] = _nested(40)
    assert post_event(client, writer_token, envelope).status_code == 202


@pytest.mark.parametrize('path', ['/v1/events', '/v1/logs'])
def test_stalled_body_is_answered_with_a_retryable_503(writer_token, monkeypatch, path):
    monkeypatch.setattr(settings, 'request_body_timeout_seconds', 0.05)
    sent = []

    async def exchange():
        messages = [{'type': 'http.request', 'body': b'{', 'more_body': True}]

        async def receive():
            if messages:
                return messages.pop(0)
            await asyncio.sleep(5)
            return {'type': 'http.disconnect'}

        async def send(message):
            sent.append(message)

        headers = {'authorization': f'Bearer {writer_token}', 'content-type': 'application/json', 'idempotency-key': 'x'}
        await app({
            'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1', 'method': 'POST', 'scheme': 'http',
            'path': path, 'raw_path': path.encode(), 'query_string': b'', 'root_path': '',
            'headers': [(name.encode(), value.encode()) for name, value in headers.items()],
            'client': ('testclient', 1), 'server': ('testserver', 80),
        }, receive, send)

    asyncio.run(exchange())
    assert sent[0]['status'] == 503
    assert dict(sent[0]['headers'])[b'retry-after'] == b'5'
    assert json.loads(sent[1]['body'])['code'] == 'body_timeout'


def test_feedback_revision_beyond_storage_range_is_422(writer_token):
    envelope = load_fixture('feedback_upserted')
    envelope['data']['revision'] = 2**31
    response = post_event(client, writer_token, envelope)
    assert (response.status_code, response.json()['code']) == (422, 'schema_invalid')


def test_values_at_storage_limits_are_accepted(writer_token):
    envelope = _fresh_completed()
    envelope['data']['sources'][0]['rank'] = 2**31 - 1
    envelope['data']['duration_ms'] = 2**63 - 1
    assert post_event(client, writer_token, envelope).status_code == 202
