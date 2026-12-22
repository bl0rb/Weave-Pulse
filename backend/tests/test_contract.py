import os
from pathlib import Path

import pytest

from app.services.event_validation import EventRejected, validate_envelope
from tests.conftest import CONTRACTS_DIR, fixture_names, load_fixture

WEAVE_CONTRACTS_ENV = 'WEAVE_CONTRACTS_DIR'
INVALID_CODES = {
    'benchmark_without_run': 'schema_invalid',
    'content_in_quality_profile': 'schema_invalid',
    'free_error_code': 'schema_invalid',
    'missing_tenant': 'schema_invalid',
    'non_utc_timestamp': 'schema_invalid',
    'production_with_run': 'schema_invalid',
    'revision_zero': 'schema_invalid',
    'unknown_content_field': 'schema_invalid',
    'unknown_major': 'unsupported_schema_version',
    'unknown_outcome': 'schema_invalid',
}


def _contract_files(root: Path) -> dict[str, bytes]:
    files = {'quality-event.v1.schema.json': (root / 'quality-event.v1.schema.json').read_bytes()}
    for path in sorted((root / 'fixtures' / 'quality').rglob('*.json')):
        files[str(path.relative_to(root))] = path.read_bytes()
    return files


@pytest.mark.parametrize('name', fixture_names('valid'))
def test_valid_fixture_is_accepted(name):
    event = validate_envelope(load_fixture(name))
    assert str(event.event_id) == load_fixture(name)['event_id']


@pytest.mark.parametrize('name', fixture_names('invalid'))
def test_invalid_fixture_is_rejected_with_code(name):
    with pytest.raises(EventRejected) as rejected:
        validate_envelope(load_fixture(name, 'invalid'))
    assert rejected.value.status_code == 422
    assert rejected.value.code == INVALID_CODES[name]


def test_every_invalid_fixture_has_an_expected_code():
    assert set(fixture_names('invalid')) == set(INVALID_CODES)


def test_vendored_contract_matches_weave():
    weave_dir = os.environ.get(WEAVE_CONTRACTS_ENV)
    if not weave_dir:
        pytest.skip(f'{WEAVE_CONTRACTS_ENV} is not set')
    assert _contract_files(CONTRACTS_DIR) == _contract_files(Path(weave_dir))


def test_minor_version_and_unknown_fields_are_accepted():
    envelope = load_fixture('answer_completed')
    envelope['schema_version'] = '1.42'
    envelope['new_optional_field'] = {'nested': [1, 2]}
    envelope['data']['sources'][0]['new_source_field'] = 'x'
    validate_envelope(envelope)


def test_impossible_calendar_date_is_rejected():
    envelope = load_fixture('answer_completed')
    envelope['occurred_at'] = '2026-02-30T10:00:00Z'
    with pytest.raises(EventRejected) as rejected:
        validate_envelope(envelope)
    assert rejected.value.code == 'invalid_timestamp'


def test_far_future_timestamp_is_rejected():
    envelope = load_fixture('answer_completed')
    envelope['occurred_at'] = '2999-01-01T00:00:00Z'
    with pytest.raises(EventRejected) as rejected:
        validate_envelope(envelope)
    assert rejected.value.code == 'invalid_timestamp'


def test_rejection_message_does_not_echo_values():
    envelope = load_fixture('free_error_code', 'invalid')
    with pytest.raises(EventRejected) as rejected:
        validate_envelope(envelope)
    assert 'Traceback' not in rejected.value.message
    assert '$.data' in rejected.value.message
