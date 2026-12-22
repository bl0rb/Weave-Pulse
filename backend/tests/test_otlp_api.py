import asyncio
import gc
import gzip
import json
import threading
import time
import weakref

import httpx
import pytest
from google.protobuf.message import DecodeError
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
from sqlalchemy import delete, func, select

from app.api import otlp as otlp_api
from app.core.config import settings
from app.core.db import Base, SessionLocal, engine
from app.main import app
from app.models.models import EventInbox
from app.services.event_validation import parse_utc_timestamp, validate_envelope
from app.services import otlp
from app.services.otlp import JSON, PROTOBUF, RequestTooLarge, UndecodableRequest, decompress
from tests.conftest import (
    client,
    drain_jobs,
    fixture_names,
    load_fixture,
    make_token,
    new_uuid,
    otlp_request,
    parse_logs_response,
    post_event,
    post_logs,
    stored_records,
)

ORDERED_FIXTURES = [
    'answer_completed_clarify',
    'feedback_deleted',
    'feedback_upserted',
    'answer_completed',
    'forward_compatible_minor',
    'feedback_full_content',
    'answer_failed',
    'answer_cancelled',
    'benchmark_answer',
]


def _inbox_count() -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(EventInbox))


def _reset() -> None:
    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(delete(table))


def _ingest_over(path: str, names: list[str]) -> dict:
    token = make_token()
    envelopes = [load_fixture(name) for name in names]
    if path == 'http':
        for envelope in envelopes:
            assert post_event(client, token, envelope).status_code == 202
    else:
        response = post_logs(client, token, otlp_request(envelopes))
        assert response.status_code == 200
        assert not parse_logs_response(response).partial_success.rejected_log_records
    drain_jobs()
    records = stored_records()
    for row in records['inbox']:
        assert row['status'] in ('processed', 'conflict', 'suppressed')
    _reset()
    return records


@pytest.mark.parametrize('name', fixture_names('valid'))
def test_each_fixture_gives_the_same_record_over_both_paths(name):
    over_http = _ingest_over('http', [name])
    over_otlp = _ingest_over('otlp', [name])
    assert over_http == over_otlp
    assert over_http['inbox']


def test_fixture_sequence_gives_the_same_records_over_both_paths():
    names = [*ORDERED_FIXTURES, 'erasure_requested']
    over_http = _ingest_over('http', ORDERED_FIXTURES)
    over_otlp = _ingest_over('otlp', ORDERED_FIXTURES)
    assert over_http == over_otlp
    assert len(over_http['answers']) == 4
    assert _ingest_over('http', names) == _ingest_over('otlp', names)


@pytest.mark.parametrize('media_type', [PROTOBUF, JSON])
@pytest.mark.parametrize('compress', [False, True])
def test_encodings_are_accepted(writer_token, media_type, compress):
    request = otlp_request([load_fixture('answer_completed'), load_fixture('answer_failed')])
    response = post_logs(client, writer_token, request, media_type=media_type, compress=compress)
    assert response.status_code == 200
    assert response.headers['content-type'].startswith(media_type)
    assert not parse_logs_response(response).HasField('partial_success')
    assert _inbox_count() == 2


def test_replay_is_idempotent(writer_token):
    request = otlp_request([load_fixture('answer_completed')])
    assert post_logs(client, writer_token, request).status_code == 200
    response = post_logs(client, writer_token, request)
    assert response.status_code == 200
    assert not parse_logs_response(response).partial_success.rejected_log_records
    assert _inbox_count() == 1


@pytest.mark.parametrize('media_type', [PROTOBUF, JSON])
def test_partial_rejection(writer_token, media_type):
    assert post_event(client, writer_token, load_fixture('answer_failed')).status_code == 202
    conflicting = load_fixture('answer_failed')
    conflicting['data']['error_code'] = 'internal'
    wrong_tenant = load_fixture('answer_cancelled')
    wrong_tenant['tenant_id'] = 'other'
    envelopes = [
        load_fixture('answer_completed'),
        *[load_fixture(name, 'invalid') for name in fixture_names('invalid')],
        conflicting,
        wrong_tenant,
        '{not json',
    ]
    response = post_logs(client, writer_token, otlp_request(envelopes), media_type=media_type)
    assert response.status_code == 200
    partial = parse_logs_response(response).partial_success
    assert partial.rejected_log_records == len(envelopes) - 1
    assert 'schema_invalid' in partial.error_message
    assert 'Traceback' not in partial.error_message
    assert _inbox_count() == 2


def test_conflict_and_tenant_mismatch_are_reported(writer_token):
    assert post_event(client, writer_token, load_fixture('answer_failed')).status_code == 202
    conflicting = load_fixture('answer_failed')
    conflicting['data']['error_code'] = 'internal'
    wrong_tenant = load_fixture('answer_cancelled')
    wrong_tenant['tenant_id'] = 'other'
    response = post_logs(client, writer_token, otlp_request([conflicting, wrong_tenant]))
    partial = parse_logs_response(response).partial_success
    assert partial.rejected_log_records == 2
    assert 'record 0: conflict' in partial.error_message
    assert 'record 1: tenant_mismatch' in partial.error_message


def test_event_name_must_match(writer_token):
    request = otlp_request([load_fixture('answer_completed')], event_names=['weave.answer.failed'])
    partial = parse_logs_response(post_logs(client, writer_token, request)).partial_success
    assert partial.rejected_log_records == 1
    assert 'event_name_mismatch' in partial.error_message


def test_missing_event_name_and_timestamp_are_accepted(writer_token):
    request = otlp_request([load_fixture('answer_completed')], event_names=[''], times=[0])
    request.resource_logs[0].scope_logs[0].log_records[0].ClearField('time_unix_nano')
    response = post_logs(client, writer_token, request)
    assert not parse_logs_response(response).partial_success.rejected_log_records
    assert _inbox_count() == 1


def test_timestamp_must_match_to_the_millisecond(writer_token):
    envelope = load_fixture('answer_completed')
    occurred = parse_utc_timestamp(envelope['occurred_at'])[1]
    same_millisecond = otlp_request([envelope], times=[occurred + 999_999])
    response = post_logs(client, writer_token, same_millisecond)
    assert not parse_logs_response(response).partial_success.rejected_log_records
    later = load_fixture('answer_failed')
    shifted = otlp_request([later], times=[parse_utc_timestamp(later['occurred_at'])[1] + 1_000_000])
    partial = parse_logs_response(post_logs(client, writer_token, shifted)).partial_success
    assert partial.rejected_log_records == 1
    assert 'timestamp_mismatch' in partial.error_message


def _fill(target, value):
    if value is None:
        return
    if isinstance(value, bool):
        target.bool_value = value
    elif isinstance(value, int):
        target.int_value = value
    elif isinstance(value, float):
        target.double_value = value
    elif isinstance(value, str):
        target.string_value = value
    elif isinstance(value, list):
        target.array_value.SetInParent()
        for item in value:
            _fill(target.array_value.values.add(), item)
    else:
        target.kvlist_value.SetInParent()
        for key, item in value.items():
            entry = target.kvlist_value.values.add()
            entry.key = key
            _fill(entry.value, item)


def kvlist_request(*envelopes: dict) -> ExportLogsServiceRequest:
    request = ExportLogsServiceRequest()
    scope_logs = request.resource_logs.add().scope_logs.add()
    for envelope in envelopes:
        record = scope_logs.log_records.add()
        record.event_name = envelope['event_name']
        _fill(record.body, envelope)
    return request


def test_kvlist_body_is_accepted(writer_token):
    envelope = load_fixture('answer_completed')
    response = post_logs(client, writer_token, kvlist_request(envelope))
    assert not parse_logs_response(response).partial_success.rejected_log_records
    replay = post_event(client, writer_token, envelope)
    assert replay.json()['status'] == 'duplicate'


def test_oversized_record_is_rejected(writer_token):
    envelope = load_fixture('answer_completed')
    envelope['padding'] = 'x' * (256 * 1024)
    partial = parse_logs_response(post_logs(client, writer_token, otlp_request([envelope]))).partial_success
    assert partial.rejected_log_records == 1
    assert 'too_large' in partial.error_message


def test_undecodable_request_is_400(writer_token):
    headers = {'Authorization': f'Bearer {writer_token}', 'Content-Type': PROTOBUF}
    assert client.post('/v1/logs', content=b'\xff\xff\xff', headers=headers).status_code == 400
    headers['Content-Type'] = JSON
    assert client.post('/v1/logs', content=b'{"resourceLogs": 5}', headers=headers).status_code == 400
    headers['Content-Encoding'] = 'gzip'
    assert client.post('/v1/logs', content=b'not gzip', headers=headers).status_code == 400


def test_hex_trace_ids_in_json_are_accepted(writer_token):
    document = {
        'resourceLogs': [{'scopeLogs': [{'logRecords': [{
            'traceId': '4bf92f3577b34da6a3ce929d0e0e4736',
            'spanId': '00f067aa0ba902b7',
            'body': {'stringValue': json.dumps(load_fixture('answer_completed'))},
        }]}]}],
    }
    headers = {'Authorization': f'Bearer {writer_token}', 'Content-Type': JSON}
    response = client.post('/v1/logs', content=json.dumps(document), headers=headers)
    assert response.status_code == 200
    assert response.json() == {}
    assert _inbox_count() == 1


def test_wrong_content_type_is_415(writer_token):
    headers = {'Authorization': f'Bearer {writer_token}', 'Content-Type': 'text/plain'}
    assert client.post('/v1/logs', content=b'x', headers=headers).status_code == 415


def test_credentials_are_required():
    request = otlp_request([load_fixture('answer_completed')])
    assert post_logs(client, 'pulse_unknown', request).status_code == 401
    reader = make_token(('analytics:read',), installation_id=None)
    assert post_logs(client, reader, request).status_code == 403


def test_whole_number_doubles_hash_like_integers_across_paths(writer_token):
    envelope = load_fixture('answer_completed')
    envelope['data']['sources'][0]['score'] = 1
    assert post_event(client, writer_token, envelope).status_code == 202
    as_doubles = json.loads(json.dumps(envelope))
    as_doubles['data']['sources'][0]['score'] = 1.0
    as_doubles['data']['duration_ms'] = float(envelope['data']['duration_ms'])
    partial = parse_logs_response(post_logs(client, writer_token, kvlist_request(as_doubles))).partial_success
    assert partial.rejected_log_records == 0
    assert _inbox_count() == 1


def _fresh(name: str = 'answer_completed') -> dict:
    envelope = load_fixture(name)
    envelope.update(event_id=new_uuid(), answer_id=new_uuid())
    return envelope


def test_non_finite_kvlist_double_rejects_only_that_record(writer_token):
    bad = _fresh()
    bad['data']['sources'][0]['score'] = float('nan')
    good = _fresh()
    response = post_logs(client, writer_token, kvlist_request(good, bad))
    assert response.status_code == 200
    partial = parse_logs_response(response).partial_success
    assert partial.rejected_log_records == 1
    assert 'record 1: schema_invalid' in partial.error_message
    assert _inbox_count() == 1


def test_out_of_range_number_in_string_body_rejects_only_that_record(writer_token):
    good = _fresh()
    bad = json.dumps(_fresh()).replace('"score": 0.91', '"score": 1e400')
    assert '1e400' in bad
    response = post_logs(client, writer_token, otlp_request([good, bad]))
    assert response.status_code == 200
    partial = parse_logs_response(response).partial_success
    assert partial.rejected_log_records == 1
    assert 'record 1: invalid_json' in partial.error_message


def test_deeply_nested_bodies_are_rejected(writer_token):
    deep = '[' * 120_000 + ']' * 120_000
    response = post_logs(client, writer_token, otlp_request([_fresh(), deep]))
    assert response.status_code == 200
    partial = parse_logs_response(response).partial_success
    assert partial.rejected_log_records == 1
    assert 'record 1: invalid_json' in partial.error_message

    headers = {'Authorization': f'Bearer {writer_token}', 'Content-Type': JSON}
    response = client.post('/v1/logs', content=('{"a":' + deep + '}').encode(), headers=headers)
    assert response.status_code == 400


def test_multi_member_gzip_is_fully_decompressed():
    assert decompress(gzip.compress(b'abc') + gzip.compress(b'def'), 'gzip', 1000) == b'abcdef'
    assert decompress(gzip.compress(b'abc') + b'\x00' * 8, 'gzip', 1000) == b'abc'
    with pytest.raises(RequestTooLarge):
        decompress(gzip.compress(b'a' * 600) + gzip.compress(b'b' * 600), 'gzip', 1000)
    with pytest.raises(UndecodableRequest):
        decompress(gzip.compress(b'abc') + gzip.compress(b'def')[:-4], 'gzip', 1000)
    with pytest.raises(UndecodableRequest):
        decompress(gzip.compress(b'abc') + b'garbage', 'gzip', 1000)


def test_multi_member_gzip_request_keeps_every_record(writer_token):
    first, second = otlp_request([_fresh()]), otlp_request([_fresh()])
    body = gzip.compress(first.SerializeToString()) + gzip.compress(second.SerializeToString())
    headers = {'Authorization': f'Bearer {writer_token}', 'Content-Type': PROTOBUF, 'Content-Encoding': 'gzip'}
    response = client.post('/v1/logs', content=body, headers=headers)
    assert response.status_code == 200
    assert _inbox_count() == 2


def test_gzip_member_count_is_limited(writer_token):
    member = gzip.compress(b'')
    assert decompress(member * 100, 'gzip', 1000) == b''
    with pytest.raises(UndecodableRequest):
        decompress(member * 101, 'gzip', 1000)
    headers = {'Authorization': f'Bearer {writer_token}', 'Content-Type': PROTOBUF, 'Content-Encoding': 'gzip'}
    response = client.post('/v1/logs', content=member * 101, headers=headers)
    assert (response.status_code, response.json()['code']) == (400, 'undecodable')


def test_log_record_count_is_limited(writer_token, monkeypatch):
    monkeypatch.setattr(otlp, 'MAX_LOG_RECORDS', 3)
    accepted = otlp_request([_fresh() for _ in range(3)])
    assert post_logs(client, writer_token, accepted).status_code == 200
    assert _inbox_count() == 3
    rejected = otlp_request([_fresh() for _ in range(2)])
    rejected.resource_logs.add().scope_logs.add().CopyFrom(rejected.resource_logs[0].scope_logs[0])
    response = post_logs(client, writer_token, rejected)
    assert (response.status_code, response.json()['code']) == (413, 'too_large')
    assert _inbox_count() == 3


@pytest.mark.parametrize('media_type', [PROTOBUF, JSON])
@pytest.mark.parametrize('level', ['resource_logs', 'scope_logs'])
def test_empty_log_containers_are_limited(writer_token, monkeypatch, media_type, level):
    monkeypatch.setattr(otlp, 'MAX_LOG_RECORDS', 3)

    def containers(count: int) -> ExportLogsServiceRequest:
        request = ExportLogsServiceRequest()
        for index in range(count):
            if level == 'resource_logs' or index % 2 == 0:
                resource_logs = request.resource_logs.add()
            if level == 'scope_logs':
                resource_logs.scope_logs.add()
        return request

    assert post_logs(client, writer_token, containers(3), media_type=media_type).status_code == 200
    response = post_logs(client, writer_token, containers(4), media_type=media_type)
    assert (response.status_code, response.json()['code']) == (413, 'too_large')


def test_records_in_separate_resources_count_once(writer_token, monkeypatch):
    monkeypatch.setattr(otlp, 'MAX_LOG_RECORDS', 3)
    request = ExportLogsServiceRequest()
    for _ in range(3):
        request.resource_logs.extend(otlp_request([_fresh()]).resource_logs)
    assert post_logs(client, writer_token, request).status_code == 200
    assert _inbox_count() == 3


def test_every_request_of_valid_events_within_the_size_limit_stays_below_the_record_limit():
    smallest = load_fixture('answer_failed')
    smallest.pop('trace_id', None)
    smallest.update(event_name='weave.feedback.deleted', tenant_id='t', installation_id='i', collection_scope=[])
    smallest['data'] = {'revision': 1}
    validate_envelope(smallest)
    request = ExportLogsServiceRequest()
    records = request.resource_logs.add().scope_logs.add().log_records
    for _ in range(1000):
        _fill(records.add().body, smallest)
    average = request.ByteSize() / 1000
    assert settings.max_request_body_bytes / average < otlp.MAX_LOG_RECORDS


def test_requests_are_decoded_outside_the_event_loop(writer_token, monkeypatch):
    threads = []

    def decode(*args):
        threads.append(threading.current_thread().name)
        return otlp.decode_records(*args)

    monkeypatch.setattr(otlp_api, 'decode_records', decode)
    assert post_logs(client, writer_token, otlp_request([_fresh()]), compress=True).status_code == 200
    assert threads and 'worker thread' in threads[0].lower()


def test_parallel_requests_are_decoded_with_limited_concurrency(writer_token, monkeypatch):
    lock = threading.Lock()
    active = 0
    peak = 0

    def decode(*args):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        return otlp.decode_records(*args)

    async def post_all() -> list[int]:
        headers = {'Authorization': f'Bearer {writer_token}', 'Content-Type': PROTOBUF}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://testserver') as parallel:
            responses = await asyncio.gather(*(parallel.post('/v1/logs', headers=headers) for _ in range(8)))
        return [response.status_code for response in responses]

    monkeypatch.setattr(otlp_api, 'decode_records', decode)
    assert asyncio.run(post_all()) == [200] * 8
    assert peak == otlp_api.MAX_PARALLEL_DECODES


@pytest.mark.parametrize('suffix, status', [(b'', 413), (b'\xff', 400)])
def test_refused_request_is_released_without_the_garbage_collector(writer_token, monkeypatch, suffix, status):
    class TrackedRequest:
        def __init__(self) -> None:
            self.resource_logs = [None] * (otlp.MAX_LOG_RECORDS + 1)
            created.append(weakref.ref(self))

        def ParseFromString(self, body: bytes) -> None:
            if body.endswith(b'\xff'):
                raise DecodeError()

    created = []
    monkeypatch.setattr(otlp, 'ExportLogsServiceRequest', TrackedRequest)
    headers = {'Authorization': f'Bearer {writer_token}', 'Content-Type': PROTOBUF}
    gc.collect()
    gc.disable()
    try:
        response = client.post('/v1/logs', content=b'x' + suffix, headers=headers)
        assert response.status_code == status
        assert [reference() for reference in created] == [None]
    finally:
        gc.enable()
