import asyncio
import dataclasses
import os
import subprocess
import sys
import threading
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.orm import sessionmaker

from app.core.auth import issue_token
from app.core.db import Base, engine_kwargs, get_db
from app.main import app
from app.models.models import Answer, EventInbox, FeedbackHistory, ProcessingJob
from app.services.event_validation import EventRejected, validate_envelope
from app.services.ingest import ingest_event
from app.services.projection import lock_answer
from app.worker import JOB_FAILED, process_next_job, reopen_failed_jobs
from tests.conftest import (
    drain_jobs,
    load_fixture,
    new_uuid,
    otlp_request,
    parse_logs_response,
    post_event,
    post_logs,
    stored_records,
)
from tests.test_analytics import completed_event
from tests.test_migrations import assert_unattributed_answers_are_backfilled
from tests.test_otlp_api import ORDERED_FIXTURES

pytestmark = pytest.mark.postgres

BACKEND_DIR = Path(__file__).resolve().parent.parent
TABLES = {
    'api_tokens', 'event_inbox', 'processing_jobs', 'answers', 'answer_collections', 'answer_metadata',
    'answer_sources',
    'answer_content', 'feedback_history', 'answer_checks', 'golden_sets', 'golden_set_cases', 'eval_runs',
    'eval_results', 'eval_run_collections', 'eval_reports', 'eval_targets', 'erasure_markers',
}


def _alembic_config() -> Config:
    cfg = Config()
    cfg.set_main_option('script_location', str(BACKEND_DIR / 'alembic'))
    return cfg


@pytest.fixture
def pg_sessions(postgres_url):
    command.upgrade(_alembic_config(), 'head')
    engine = create_engine(postgres_url, **engine_kwargs(postgres_url))
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    try:
        yield factory
    finally:
        engine.dispose()


@pytest.fixture
def pg_client(pg_sessions):
    def override():
        db = pg_sessions()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


def _token(factory, **kwargs) -> str:
    with factory() as db:
        _, raw = issue_token(
            db, label='test', tenant_id='demo', installation_id=kwargs.get('installation_id', 'weave-eu-01'),
            scopes=kwargs.get('scopes', ('events:write',)),
            allowed_collections=kwargs.get('allowed_collections', ()),
        )
        db.commit()
    return raw


def test_migrations_up_and_down_match_models(postgres_url):
    cfg = _alembic_config()
    command.upgrade(cfg, 'head')
    engine = create_engine(postgres_url)
    try:
        assert TABLES <= set(inspect(engine).get_table_names())
        with engine.connect() as connection:
            diff = compare_metadata(MigrationContext.configure(connection, opts={'compare_type': True}), Base.metadata)
        assert diff == []
        command.downgrade(cfg, 'base')
        assert set(inspect(engine).get_table_names()) <= {'alembic_version'}
        command.upgrade(cfg, 'head')
        assert TABLES <= set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_answers_without_a_collection_are_attributed_to_none_on_postgres(postgres_url):
    cfg = _alembic_config()
    command.upgrade(cfg, '0003_answer_metadata')
    engine = create_engine(postgres_url)
    try:
        assert_unattributed_answers_are_backfilled(
            engine, Base.metadata.tables['answers'], Base.metadata.tables['answer_collections'],
            lambda: command.upgrade(cfg, 'head'),
        )
    finally:
        engine.dispose()


@pytest.mark.parametrize('revision', [None, 'head', '9999_future'])
def test_entrypoint_explains_an_unknown_database_revision(postgres_url, tmp_path, revision):
    if revision is not None:
        command.upgrade(_alembic_config(), 'head')
    if revision == '9999_future':
        engine = create_engine(postgres_url)
        with engine.begin() as connection:
            connection.execute(text('UPDATE alembic_version SET version_num = :revision'), {'revision': revision})
        engine.dispose()
    server = tmp_path / 'uvicorn'
    server.write_text('#!/bin/sh\necho server started\n')
    server.chmod(0o755)
    env = os.environ | {
        'PATH': f'{tmp_path}:{Path(sys.executable).parent}:{os.environ["PATH"]}',
        'PULSE_DATABASE_URL': postgres_url,
        'RUN_ALEMBIC_ON_STARTUP': 'true',
    }
    result = subprocess.run(
        ['sh', 'entrypoint.sh'], cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=60
    )
    known = revision != '9999_future'
    assert (result.returncode == 0) is known, result.stderr
    assert ('server started' in result.stdout) is known
    assert ("database revision '9999_future' is unknown" in result.stderr) is not known
    assert ('RUN_ALEMBIC_ON_STARTUP=false' in result.stderr) is not known


def _race(count: int, target) -> list:
    barrier = threading.Barrier(count)
    results: list = [None] * count

    def run(index: int) -> None:
        barrier.wait()
        try:
            results[index] = target(index)
        except Exception as exc:
            results[index] = exc

    threads = [threading.Thread(target=run, args=(index,)) for index in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def test_concurrent_duplicate_insert(pg_sessions):
    event = validate_envelope(load_fixture('answer_completed'))

    def ingest(_):
        with pg_sessions() as db:
            return ingest_event(db, event, transport='http').status

    results = _race(8, ingest)
    assert sorted(results) == ['accepted'] + ['duplicate'] * 7
    with pg_sessions() as db:
        assert db.scalar(select(func.count()).select_from(EventInbox)) == 1
        assert db.scalar(select(func.count()).select_from(ProcessingJob)) == 1


def test_concurrent_conflicting_insert(pg_sessions):
    base = load_fixture('answer_completed')
    variants = []
    for outcome in ('answered', 'refused', 'other', 'clarify'):
        envelope = dict(base, data=dict(base['data'], outcome=outcome))
        variants.append(validate_envelope(envelope))

    def ingest(index):
        with pg_sessions() as db:
            return ingest_event(db, variants[index], transport='http').status

    results = _race(len(variants), ingest)
    assert [result for result in results if result == 'accepted'] == ['accepted']
    rejected = [result for result in results if isinstance(result, EventRejected)]
    assert len(rejected) == len(variants) - 1
    assert {result.status_code for result in rejected} == {409}


def test_skip_locked_claims_other_jobs(pg_sessions):
    for name in ('answer_completed', 'answer_failed'):
        with pg_sessions() as db:
            ingest_event(db, validate_envelope(load_fixture(name)), transport='http')
    holder = pg_sessions()
    try:
        held = holder.scalar(
            select(ProcessingJob).order_by(ProcessingJob.id).limit(1).with_for_update(skip_locked=True)
        )
        with pg_sessions() as db:
            assert process_next_job(db) is True
            assert process_next_job(db) is False
        with pg_sessions() as db:
            assert db.execute(select(ProcessingJob.id, ProcessingJob.status)).all() == [(held.id, 'pending')]
    finally:
        holder.rollback()
        holder.close()
    with pg_sessions() as db:
        assert process_next_job(db) is True
        assert db.scalar(select(func.count()).select_from(ProcessingJob)) == 0
        assert set(db.scalars(select(EventInbox.status))) == {'processed'}


def test_parallel_workers_attach_feedback(pg_sessions):
    answer_ids = [new_uuid() for _ in range(15)]
    with pg_sessions() as db:
        for answer_id in answer_ids:
            completed = load_fixture('answer_completed')
            completed.update(event_id=new_uuid(), answer_id=answer_id)
            feedback = load_fixture('feedback_upserted')
            feedback.update(event_id=new_uuid(), answer_id=answer_id)
            feedback['data'] = {'revision': 1, 'rating': 'wrong', 'reason_code': 'incorrect'}
            for envelope in (feedback, completed):
                ingest_event(db, validate_envelope(envelope), transport='http')

    def work(_):
        with pg_sessions() as db:
            count = 0
            while process_next_job(db):
                count += 1
            return count

    results = _race(4, work)
    assert sum(results) == 30
    with pg_sessions() as db:
        assert set(db.scalars(select(FeedbackHistory.state))) == {'attached'}
        assert set(db.scalars(select(Answer.feedback_rating))) == {'wrong'}
        assert db.scalar(select(func.count()).select_from(Answer)) == 15


def test_failed_events_are_counted_and_reopened(pg_client, pg_sessions):
    reader = _token(pg_sessions, scopes=('analytics:read', 'quality:admin'), allowed_collections=('service',))
    headers = {'Authorization': f'Bearer {reader}'}
    assert post_event(pg_client, _token(pg_sessions), completed_event()).status_code == 202
    with pg_sessions() as db:
        db.scalar(select(ProcessingJob)).status = JOB_FAILED
        db.scalar(select(EventInbox)).status = JOB_FAILED
        db.commit()
    for failed, processed in ((1, True), (0, False)):
        report = pg_client.get('/v1/analytics/summary', headers=headers).json()
        assert report['data_gaps']['events_failed'] == failed
        with pg_sessions() as db:
            assert reopen_failed_jobs(db) == failed
            db.commit()
            assert process_next_job(db) is processed
    with pg_sessions() as db:
        assert db.scalar(select(EventInbox.status)) == 'processed'
        assert db.scalar(select(func.count()).select_from(Answer)) == 1


def test_advisory_lock_is_taken(pg_sessions):
    with pg_sessions() as db:
        lock_answer(db, 'demo', 'weave-eu-01', uuid.uuid4())
        held = db.scalar(text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid()"))
        assert held == 1
        db.rollback()


def _records_over(pg_client, pg_sessions, path: str, names: list[str]) -> dict:
    token = _token(pg_sessions, installation_id='weave-eu-01')
    envelopes = [load_fixture(name) for name in names]
    if path == 'http':
        for envelope in envelopes:
            assert post_event(pg_client, token, envelope).status_code == 202
    else:
        response = post_logs(pg_client, token, otlp_request(envelopes))
        assert not parse_logs_response(response).partial_success.rejected_log_records
    drain_jobs(pg_sessions)
    return stored_records(pg_sessions)


def test_both_paths_give_the_same_records(pg_client, pg_sessions, postgres_url):
    over_http = _records_over(pg_client, pg_sessions, 'http', ORDERED_FIXTURES)
    with pg_sessions() as db:
        for table in reversed(Base.metadata.sorted_tables):
            db.execute(table.delete())
        db.commit()
    over_otlp = _records_over(pg_client, pg_sessions, 'otlp', ORDERED_FIXTURES)
    assert over_http == over_otlp
    assert len(over_http['answers']) == 4

    replay = post_event(pg_client, _token(pg_sessions), load_fixture('answer_completed'))
    assert replay.status_code == 200 and replay.json()['status'] == 'duplicate'
    wrong = load_fixture('answer_failed')
    wrong['tenant_id'] = 'other'
    assert post_event(pg_client, _token(pg_sessions), wrong).json()['code'] == 'tenant_mismatch'


def test_values_at_storage_limits_are_projected(pg_client, pg_sessions):
    token = _token(pg_sessions)
    completed = load_fixture('answer_completed')
    data = completed['data']
    data['sources'][0]['rank'] = 2**31 - 1
    data['retrieval']['result_count'] = 2**31 - 1
    data.update(duration_ms=2**63 - 1, ttft_ms=2**63 - 1, input_tokens=2**63 - 1, output_tokens=2**63 - 1)
    completed['schema_version'] = '1.' + '0' * 14
    assert post_event(pg_client, token, completed).status_code == 202
    feedback = load_fixture('feedback_upserted')
    feedback['data']['revision'] = 2**31 - 1
    assert post_event(pg_client, token, feedback).status_code == 202
    too_large = load_fixture('answer_failed')
    too_large['data']['duration_ms'] = 2**63
    assert post_event(pg_client, token, too_large).status_code == 422
    drain_jobs(pg_sessions)
    with pg_sessions() as db:
        assert db.scalar(select(func.count()).select_from(ProcessingJob)) == 0
        answer = db.scalar(select(Answer))
        assert (answer.duration_ms, answer.feedback_revision) == (2**63 - 1, 2**31 - 1)


def test_differencing_check_runs_on_postgres(pg_client, pg_sessions):
    writer = _token(pg_sessions)
    complement = {'bot_id': 'bot-b', 'collection_scope': ('hr',), 'metadata': {'tier': 'b'}}
    events = [
        *(completed_event(bot_id='bot-a', metadata={'tier': 'a'}) for _ in range(10)),
        *(completed_event(**complement, duration_ms=None) for _ in range(4)),
        completed_event(**complement, duration_ms=98765),
    ]
    for event in events:
        assert post_event(pg_client, writer, event).status_code == 202
    drain_jobs(pg_sessions)
    reader = _token(pg_sessions, scopes=('analytics:read',), allowed_collections=('service', 'hr'))
    filters = {'bot_id': 'bot-a', 'collection': 'service', 'from': '2026-12-01T00:00:00Z'}
    for params in (filters, {**filters, 'metadata_key': 'tier', 'metadata_value': 'a'}):
        response = pg_client.get(
            '/v1/analytics/summary', params=params, headers={'Authorization': f'Bearer {reader}'}
        )
        assert response.status_code == 200, response.text
        report = response.json()
        assert report['requests'] == 10 and report['clarify_rate'] == {'value': 0.0, 'n': 10}
        assert report['latency_ms'] == {'median': None, 'p95': None, 'n': None, 'suppressed': True}


def test_value_refused_by_the_database_is_a_rejection(pg_sessions):
    event = validate_envelope(load_fixture('answer_completed'))
    refused = dataclasses.replace(event, envelope={**event.envelope, 'extra': 'a\x00b'})
    with pg_sessions() as db:
        with pytest.raises(EventRejected) as rejection:
            ingest_event(db, refused, transport='http')
        assert (rejection.value.status_code, rejection.value.code) == (422, 'schema_invalid')
        assert ingest_event(db, event, transport='http').status == 'accepted'


def test_unstorable_record_does_not_abort_the_batch(pg_client, pg_sessions):
    envelopes = []
    for index in range(5):
        envelope = load_fixture('answer_completed')
        envelope.update(event_id=new_uuid(), answer_id=new_uuid())
        if index == 2:
            envelope['data']['bot_id'] = 'a\x00b'
        envelopes.append(envelope)
    response = post_logs(pg_client, _token(pg_sessions), otlp_request(envelopes))
    assert response.status_code == 200
    partial = parse_logs_response(response).partial_success
    assert partial.rejected_log_records == 1
    assert 'record 2: schema_invalid' in partial.error_message
    with pg_sessions() as db:
        assert db.scalar(select(func.count()).select_from(EventInbox)) == 4


@pytest.mark.parametrize('path', ['/v1/events', '/v1/logs'])
def test_no_connection_is_held_while_the_body_arrives(pg_sessions, path):
    token = _token(pg_sessions)
    engine = pg_sessions.kw['bind']
    checked_out = []

    def override():
        db = pg_sessions()
        try:
            yield db
        finally:
            db.close()

    async def exchange():
        messages = [{'type': 'http.request', 'body': b'{', 'more_body': True}, {'type': 'http.request', 'body': b''}]
        sent = []

        async def receive():
            checked_out.append(engine.pool.checkedout())
            return messages.pop(0)

        async def send(message):
            sent.append(message)

        headers = {'authorization': f'Bearer {token}', 'content-type': 'application/json', 'idempotency-key': 'x'}
        await app({
            'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1', 'method': 'POST', 'scheme': 'http',
            'path': path, 'raw_path': path.encode(), 'query_string': b'', 'root_path': '',
            'headers': [(name.encode(), value.encode()) for name, value in headers.items()],
            'client': ('testclient', 1), 'server': ('testserver', 80),
        }, receive, send)
        return sent[0]['status']

    app.dependency_overrides[get_db] = override
    try:
        assert [asyncio.run(exchange()) for _ in range(2)] == [400, 400]
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert checked_out == [0, 0, 0, 0]


def test_read_only_database_is_answered_with_a_retryable_503(pg_sessions, postgres_url):
    writer = _token(pg_sessions)
    read_only = f'{postgres_url}?options=-c%20default_transaction_read_only%3Don'
    for url in (read_only, f'{read_only}&target_session_attrs=any'):
        engine = create_engine(url, **engine_kwargs(url))

        def override():
            with sessionmaker(bind=engine)() as db:
                yield db

        app.dependency_overrides[get_db] = override
        try:
            http = TestClient(app, raise_server_exceptions=False)
            envelope = load_fixture('answer_completed')
            responses = [post_event(http, writer, envelope), post_logs(http, writer, otlp_request([envelope]))]
        finally:
            app.dependency_overrides.pop(get_db, None)
            engine.dispose()
        for response in responses:
            assert response.status_code == 503, response.text
            assert response.headers['retry-after'] == '5'
