import hashlib
import json
import math
import re
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any

from jsonschema import Draft202012Validator, ValidationError
from jsonschema.validators import extend

from app.core.config import settings

SUPPORTED_MAJOR = 1
SCHEMA_VERSION_RE = re.compile(r'^(?P<major>[0-9]+)\.(?P<minor>[0-9]+)$')
TIMESTAMP_RE = re.compile(
    r'^(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})T(?P<time>[0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.(?P<fraction>[0-9]{1,9}))?Z$'
)
TERMINAL_EVENTS = frozenset({'weave.answer.completed', 'weave.answer.failed', 'weave.answer.cancelled'})
FEEDBACK_EVENTS = frozenset({'weave.feedback.upserted', 'weave.feedback.deleted'})
ERASURE_EVENT = 'weave.data.erasure_requested'
SCHEMA_VERSION_MAX_LENGTH = 16
INT32_MAX = 2**31 - 1
INT64_MAX = 2**63 - 1
INT64_DATA_FIELDS = ('duration_ms', 'ttft_ms', 'input_tokens', 'output_tokens')
INT32_DATA_FIELDS = ('revision',)
MAX_NESTING_DEPTH = 64
TRAILING_ANCHOR_RE = re.compile(r'(?<!\\)\$$')


class EventRejected(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ValidatedEvent:
    envelope: dict[str, Any]
    event_id: uuid.UUID
    answer_id: uuid.UUID
    event_name: str
    schema_version: str
    tenant_id: str
    installation_id: str
    occurred_at: datetime
    occurred_at_unix_nano: int
    content_hash: str

    @property
    def content(self) -> dict[str, Any] | None:
        data = self.envelope.get('data') or {}
        return data.get('content')

    def without_content(self) -> dict[str, Any]:
        envelope = dict(self.envelope)
        data = dict(envelope.get('data') or {})
        data.pop('content', None)
        envelope['data'] = data
        return envelope


def _strict_pattern(validator, pattern: str, instance: Any, schema: dict[str, Any]):
    if validator.is_type(instance, 'string') and not re.search(TRAILING_ANCHOR_RE.sub(r'\\Z', pattern), instance):
        yield ValidationError(f'does not match {pattern!r}')


EventValidator = extend(Draft202012Validator, {'pattern': _strict_pattern})


@lru_cache(maxsize=4)
def _validator(schema_path: str) -> Draft202012Validator:
    with open(schema_path, encoding='utf-8') as handle:
        schema = json.load(handle)
    Draft202012Validator.check_schema(schema)
    return EventValidator(schema)


def event_validator() -> Draft202012Validator:
    return _validator(settings.event_schema_path)


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def numeric_normal_form(value: Any) -> Any:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: numeric_normal_form(item) for key, item in value.items()}
    if isinstance(value, list):
        return [numeric_normal_form(item) for item in value]
    return value


def content_hash(envelope: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(numeric_normal_form(envelope))).hexdigest()


def _reject_constant(value: str) -> None:
    raise ValueError(f'invalid JSON constant {value}')


def finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f'number out of range {value}')
    return number


def parse_event_json(raw: bytes | str) -> dict[str, Any]:
    try:
        envelope = json.loads(raw, parse_constant=_reject_constant, parse_float=finite_float)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise EventRejected(400, 'invalid_json', 'Body is not valid JSON') from None
    if not isinstance(envelope, dict):
        raise EventRejected(400, 'invalid_envelope', 'Body must be a JSON object')
    return envelope


def parse_utc_timestamp(value: str) -> tuple[datetime, int]:
    match = TIMESTAMP_RE.match(value)
    if match is None:
        raise ValueError('not an RFC 3339 UTC timestamp')
    whole = datetime.strptime(f"{match['date']}T{match['time']}", '%Y-%m-%dT%H:%M:%S').replace(tzinfo=timezone.utc)
    fraction = (match['fraction'] or '').ljust(9, '0')
    nanos = int(fraction)
    unix_nano = int(whole.timestamp()) * 1_000_000_000 + nanos
    return whole + timedelta(microseconds=nanos // 1000), unix_nano


def validate_envelope(envelope: dict[str, Any], *, now: datetime | None = None) -> ValidatedEvent:
    version = envelope.get('schema_version')
    if isinstance(version, str):
        match = SCHEMA_VERSION_RE.match(version)
        if match is not None and int(match['major']) != SUPPORTED_MAJOR:
            raise EventRejected(
                422, 'unsupported_schema_version', f'Schema major version {match["major"]} is not supported'
            )
    problem = _unstorable_reason(envelope)
    if problem is not None:
        raise EventRejected(422, 'schema_invalid', f'$: {problem}')
    error = next(event_validator().iter_errors(envelope), None)
    if error is not None:
        raise EventRejected(422, 'schema_invalid', f'{error.json_path}: {error.validator} constraint failed')
    out_of_range = _out_of_range_path(envelope)
    if out_of_range is not None:
        raise EventRejected(422, 'schema_invalid', f'{out_of_range}: value is out of range')
    try:
        occurred_at, unix_nano = parse_utc_timestamp(envelope['occurred_at'])
    except ValueError:
        raise EventRejected(422, 'invalid_timestamp', '$.occurred_at: not a valid UTC timestamp') from None
    current = now or datetime.now(timezone.utc)
    if occurred_at > current + timedelta(seconds=settings.event_max_future_skew_seconds):
        raise EventRejected(422, 'invalid_timestamp', '$.occurred_at: lies in the future')
    try:
        envelope_hash = content_hash(envelope)
    except ValueError:
        raise EventRejected(422, 'schema_invalid', '$: contains a non-finite number') from None
    return ValidatedEvent(
        envelope=envelope,
        event_id=uuid.UUID(envelope['event_id']),
        answer_id=uuid.UUID(envelope['answer_id']),
        event_name=envelope['event_name'],
        schema_version=envelope['schema_version'],
        tenant_id=envelope['tenant_id'],
        installation_id=envelope['installation_id'],
        occurred_at=occurred_at,
        occurred_at_unix_nano=unix_nano,
        content_hash=envelope_hash,
    )


def _unstorable_reason(envelope: dict[str, Any]) -> str | None:
    pending: list[tuple[Any, int]] = [(envelope, 1)]
    while pending:
        value, depth = pending.pop()
        if isinstance(value, str):
            if '\x00' in value:
                return 'contains a NUL character'
        elif isinstance(value, (dict, list)):
            if depth > MAX_NESTING_DEPTH:
                return 'is nested too deeply'
            if isinstance(value, dict):
                pending.extend((key, depth) for key in value)
                value = value.values()
            pending.extend((item, depth + 1) for item in value)
    return None


def _exceeds(value: Any, limit: int) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) > limit


def _out_of_range_path(envelope: dict[str, Any]) -> str | None:
    if len(envelope['schema_version']) > SCHEMA_VERSION_MAX_LENGTH:
        return '$.schema_version'
    data = envelope['data']
    limits = {**dict.fromkeys(INT64_DATA_FIELDS, INT64_MAX), **dict.fromkeys(INT32_DATA_FIELDS, INT32_MAX)}
    for field, limit in limits.items():
        if _exceeds(data.get(field), limit):
            return f'$.data.{field}'
    retrieval = data.get('retrieval')
    if isinstance(retrieval, dict) and _exceeds(retrieval.get('result_count'), INT32_MAX):
        return '$.data.retrieval.result_count'
    sources = data.get('sources')
    for index, source in enumerate(sources if isinstance(sources, list) else []):
        if isinstance(source, dict) and _exceeds(source.get('rank'), INT32_MAX):
            return f'$.data.sources[{index}].rank'
        if isinstance(source, dict) and _exceeds(source.get('score'), sys.float_info.max):
            return f'$.data.sources[{index}].score'
    return None


def check_credential_match(event: ValidatedEvent, *, tenant_id: str, installation_id: str | None) -> None:
    if event.tenant_id != tenant_id or event.installation_id != installation_id:
        raise EventRejected(
            422, 'tenant_mismatch', 'tenant_id or installation_id does not match the credential'
        )
