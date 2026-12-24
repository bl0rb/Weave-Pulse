import gzip
import json
import os
import secrets
import shutil
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from google.protobuf import json_format
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest, ExportLogsServiceResponse
from sqlalchemy import create_engine, delete, select

from app.core.config import settings

TEST_DB_PATH = Path(tempfile.gettempdir()) / f'pulse-test-{os.getpid()}.db'
settings.database_url = f'sqlite:///{TEST_DB_PATH}'
settings.secret_key = secrets.token_hex(32)

from app.core.auth import issue_token  # noqa: E402
from app.core.crypto import decrypt_content  # noqa: E402
from app.core.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models.models import (  # noqa: E402
    Answer,
    AnswerContent,
    ErasureMarker,
    EventInbox,
    FeedbackHistory,
)
from app.services.event_validation import TIMESTAMP_RE, parse_utc_timestamp  # noqa: E402
from app.services.otlp import JSON, PROTOBUF  # noqa: E402
from app.worker import process_next_job  # noqa: E402

Base.metadata.drop_all(bind=engine)
Base.metadata.create_all(bind=engine)

client = TestClient(app)

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACTS_DIR = REPO_ROOT / 'contracts' / 'events'
FIXTURES_DIR = CONTRACTS_DIR / 'fixtures' / 'quality'
TENANT = 'demo'
INSTALLATION = 'weave-eu-01'


def pytest_configure():
    if os.environ.get('CI') and shutil.which('helm') is None:
        raise pytest.UsageError('helm is required in CI, otherwise the chart tests are skipped')


def pytest_sessionfinish(session, exitstatus):
    engine.dispose()
    TEST_DB_PATH.unlink(missing_ok=True)


@pytest.fixture(autouse=True)
def _clean_tables():
    yield
    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(delete(table))


def fixture_names(kind: str) -> list[str]:
    return sorted(path.stem for path in (FIXTURES_DIR / kind).glob('*.json'))


def load_fixture(name: str, kind: str = 'valid') -> dict:
    return json.loads((FIXTURES_DIR / kind / f'{name}.json').read_text(encoding='utf-8'))


def make_token(
    scopes=('events:write',),
    *,
    tenant_id: str = TENANT,
    installation_id: str | None = INSTALLATION,
    allowed_collections=(),
    expires_days: int | None = None,
) -> str:
    with SessionLocal() as db:
        token, raw = issue_token(
            db,
            label='test',
            tenant_id=tenant_id,
            installation_id=installation_id,
            scopes=scopes,
            allowed_collections=allowed_collections,
        )
        if expires_days is not None:
            token.expires_at = datetime.now(timezone.utc) + timedelta(days=expires_days)
        db.commit()
    return raw


@pytest.fixture
def writer_token() -> str:
    return make_token()


def post_event(http, token: str, envelope: dict | bytes, *, idempotency_key: str | None = None, headers=None):
    body = envelope if isinstance(envelope, bytes) else json.dumps(envelope).encode('utf-8')
    key = idempotency_key
    if key is None and isinstance(envelope, dict):
        key = envelope.get('event_id')
    request_headers = {'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'}
    if key is not None:
        request_headers['Idempotency-Key'] = key
    request_headers.update(headers or {})
    return http.post('/v1/events', content=body, headers=request_headers)


def otlp_request(envelopes: list, *, event_names: list | None = None, times: list | None = None):
    request = ExportLogsServiceRequest()
    scope_logs = request.resource_logs.add().scope_logs.add()
    for index, envelope in enumerate(envelopes):
        record = scope_logs.log_records.add()
        if isinstance(envelope, str):
            record.body.string_value = envelope
            continue
        record.body.string_value = json.dumps(envelope)
        name = event_names[index] if event_names else envelope.get('event_name')
        if name:
            record.event_name = name
        if times and times[index] is not None:
            record.time_unix_nano = times[index]
        elif isinstance(envelope.get('occurred_at'), str) and TIMESTAMP_RE.match(envelope['occurred_at']):
            record.time_unix_nano = parse_utc_timestamp(envelope['occurred_at'])[1]
    return request


def post_logs(http, token: str, request, *, media_type: str = PROTOBUF, compress: bool = False):
    if media_type == PROTOBUF:
        body = request.SerializeToString()
    else:
        body = json_format.MessageToJson(request).encode('utf-8')
    headers = {'Authorization': f'Bearer {token}', 'Content-Type': media_type}
    if compress:
        body = gzip.compress(body)
        headers['Content-Encoding'] = 'gzip'
    return http.post('/v1/logs', content=body, headers=headers)


def parse_logs_response(response):
    message = ExportLogsServiceResponse()
    if response.headers['content-type'].startswith(PROTOBUF):
        message.ParseFromString(response.content)
    else:
        assert response.headers['content-type'].startswith(JSON)
        json_format.Parse(response.content, message)
    return message


def drain_jobs(session_factory=SessionLocal) -> int:
    processed = 0
    with session_factory() as db:
        while process_next_job(db):
            processed += 1
    return processed


def new_uuid() -> str:
    return str(uuid.uuid4())


def _plain(row, exclude: set[str]) -> dict:
    return {
        column.key: getattr(row, column.key)
        for column in row.__mapper__.column_attrs
        if column.key not in exclude
    }


def stored_records(session_factory=SessionLocal) -> dict:
    with session_factory() as db:
        answers = []
        for answer in db.scalars(select(Answer).order_by(Answer.answer_id)):
            record = _plain(answer, {'id', 'received_at', 'updated_at'})
            record['collections'] = sorted(item.collection for item in answer.collections)
            record['sources'] = [_plain(source, {'id', 'answer_ref'}) for source in answer.sources]
            answers.append(record)
        feedback = [
            _plain(row, {'id', 'received_at'})
            for row in db.scalars(select(FeedbackHistory).order_by(FeedbackHistory.answer_id, FeedbackHistory.revision))
        ]
        content = [
            {**_plain(row, {'id', 'ciphertext', 'created_at', 'expires_at'}), 'value': decrypt_content(row.ciphertext)}
            for row in db.scalars(select(AnswerContent).order_by(AnswerContent.answer_id, AnswerContent.kind))
        ]
        markers = [
            _plain(row, {'id', 'created_at', 'applied_at'})
            for row in db.scalars(select(ErasureMarker).order_by(ErasureMarker.answer_id, ErasureMarker.scope))
        ]
        inbox = [
            _plain(row, {'id', 'received_at', 'transport', 'processed_at'})
            for row in db.scalars(select(EventInbox).order_by(EventInbox.event_id))
        ]
    return {'answers': answers, 'feedback': feedback, 'content': content, 'markers': markers, 'inbox': inbox}


POSTGRES_URL_ENV = 'PULSE_TEST_DATABASE_URL'
_LOCAL_HOSTS = {'127.0.0.1', 'localhost', '::1'}


@pytest.fixture
def postgres_url(monkeypatch):
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import OperationalError

    raw = os.environ.get(POSTGRES_URL_ENV)
    if not raw:
        message = (
            f'{POSTGRES_URL_ENV} is not set: export '
            f'{POSTGRES_URL_ENV}=postgresql+psycopg://weave_test:weave_test@127.0.0.1:55432/postgres'
        )
        if os.environ.get('CI'):
            pytest.fail(message)
        pytest.skip(message)
    admin_url = make_url(raw)
    if admin_url.get_backend_name() != 'postgresql' or admin_url.host not in _LOCAL_HOSTS:
        pytest.fail(f'{POSTGRES_URL_ENV} must be a postgresql URL on {sorted(_LOCAL_HOSTS)}, got {admin_url!r}')

    name = f'pulse_test_{uuid.uuid4().hex[:12]}'
    admin = create_engine(admin_url, isolation_level='AUTOCOMMIT', future=True)
    try:
        with admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
            connection.exec_driver_sql(f'ALTER DATABASE "{name}" SET lock_timeout = \'10s\'')
            connection.exec_driver_sql(f'ALTER DATABASE "{name}" SET statement_timeout = \'120s\'')
    except OperationalError as exc:
        admin.dispose()
        pytest.fail(f'PostgreSQL at {admin_url!r} ({POSTGRES_URL_ENV}) is not reachable: {exc}')

    url = admin_url.set(database=name).render_as_string(hide_password=False)
    monkeypatch.setattr(settings, 'database_url', url)
    try:
        yield url
    finally:
        with admin.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        admin.dispose()
