import copy

import pytest
from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.models.models import GoldenSet, GoldenSetCase
from tests.conftest import client, make_token

GOLDEN_SET = {
    'name': 'service-de',
    'version': 3,
    'cases': [
        {
            'query_id': 'service-017',
            'question': 'Wie ändere ich meine Lieferadresse?',
            'expected_outcome': 'answered',
            'expected_lineage_ids': ['line-17'],
            'required_facts': ['Änderung im Kundenkonto'],
            'labels': {'topic': 'Lieferung'},
        },
        {'query_id': 'service-018', 'question': 'Was kostet der Expressversand?', 'expected_outcome': 'no_context'},
    ],
}


def _headers(token: str) -> dict:
    return {'Authorization': f'Bearer {token}'}


@pytest.fixture
def admin_token() -> str:
    return make_token(('quality:admin',), installation_id=None)


def _post(token: str, body: dict):
    return client.post('/v1/golden-sets', json=body, headers=_headers(token))


def _count(model) -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(model))


def test_create_golden_set_version(admin_token):
    response = _post(admin_token, GOLDEN_SET)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body['name'] == 'service-de'
    assert body['version'] == 3
    assert body['k_values'] == [1, 3, 5, 10]
    assert body['case_count'] == 2
    first = body['cases'][0]
    assert first['expected_lineage_ids'] == ['line-17']
    assert first['labels'] == {'topic': 'Lieferung'}
    assert len(first['case_hash']) == 64
    assert body['cases'][1]['expected_lineage_ids'] == []
    assert _count(GoldenSetCase) == 2


def test_identical_version_is_idempotent_and_changed_version_conflicts(admin_token):
    assert _post(admin_token, GOLDEN_SET).status_code == 201
    replay = _post(admin_token, GOLDEN_SET)
    assert replay.status_code == 200
    assert replay.json()['content_hash'] == _post(admin_token, GOLDEN_SET).json()['content_hash']

    changed = copy.deepcopy(GOLDEN_SET)
    changed['cases'][0]['expected_lineage_ids'] = ['line-18']
    conflict = _post(admin_token, changed)
    assert conflict.status_code == 409
    assert conflict.json()['code'] == 'golden_set_conflict'
    assert _count(GoldenSet) == 1


def test_case_hash_ignores_labels_but_not_expectations(admin_token):
    original = _post(admin_token, GOLDEN_SET).json()
    relabelled = copy.deepcopy(GOLDEN_SET)
    relabelled['version'] = 4
    relabelled['cases'][0]['labels'] = {'topic': 'Versand'}
    relabelled['cases'][1]['expected_outcome'] = 'answered'
    updated = _post(admin_token, relabelled).json()
    assert updated['cases'][0]['case_hash'] == original['cases'][0]['case_hash']
    assert updated['cases'][1]['case_hash'] != original['cases'][1]['case_hash']


@pytest.mark.parametrize(
    'mutate',
    [
        lambda body: body['cases'].append(dict(body['cases'][0])),
        lambda body: body.update(k_values=[0, 3]),
        lambda body: body.update(k_values=[51]),
        lambda body: body.update(k_values=[3, 3]),
        lambda body: body.update(cases=[]),
        lambda body: body.update(version=0),
        lambda body: body.update(name='bad/name'),
        lambda body: body['cases'][0].update(expected_outcome='great'),
        lambda body: body['cases'][0].update(expected_lineage_ids=['a', 'a']),
        lambda body: body['cases'][0].update(question='   '),
        lambda body: body['cases'][0].update(unknown=True),
    ],
)
def test_invalid_golden_sets_are_rejected(admin_token, mutate):
    body = copy.deepcopy(GOLDEN_SET)
    mutate(body)
    assert _post(admin_token, body).status_code == 422
    assert _count(GoldenSet) == 0


def test_k_values_are_sorted(admin_token):
    body = copy.deepcopy(GOLDEN_SET)
    body['k_values'] = [10, 1, 5]
    assert _post(admin_token, body).json()['k_values'] == [1, 5, 10]


def test_scopes_and_tenant_isolation(admin_token):
    runner = make_token(('eval:run',))
    assert _post(runner, GOLDEN_SET).status_code == 403
    assert _post(admin_token, GOLDEN_SET).status_code == 201

    detail = client.get('/v1/golden-sets/service-de/3', headers=_headers(admin_token))
    assert detail.status_code == 200
    assert [case['query_id'] for case in detail.json()['cases']] == ['service-017', 'service-018']
    assert detail.json()['created_at'].endswith('Z')
    assert client.get('/v1/golden-sets/service-de/3', headers=_headers(runner)).status_code == 403
    assert client.get('/v1/golden-sets', headers=_headers(runner)).status_code == 403

    other_tenant = make_token(('quality:admin',), tenant_id='other')
    missing = client.get('/v1/golden-sets/service-de/3', headers=_headers(other_tenant))
    assert missing.status_code == 404
    assert missing.json()['code'] == 'golden_set_not_found'
    assert client.get('/v1/golden-sets', headers=_headers(other_tenant)).json()['items'] == []

    writer = make_token(('events:write',))
    assert client.get('/v1/golden-sets', headers=_headers(writer)).status_code == 403


def test_list_golden_sets_with_cursor(admin_token):
    for name, version in [('alpha', 1), ('alpha', 2), ('beta', 1)]:
        body = copy.deepcopy(GOLDEN_SET)
        body.update(name=name, version=version)
        assert _post(admin_token, body).status_code == 201

    first = client.get('/v1/golden-sets', params={'limit': 2}, headers=_headers(admin_token)).json()
    assert [(item['name'], item['version']) for item in first['items']] == [('alpha', 2), ('alpha', 1)]
    assert 'cases' not in first['items'][0]
    assert first['items'][0]['case_count'] == 2
    second = client.get(
        '/v1/golden-sets', params={'limit': 2, 'cursor': first['next_cursor']}, headers=_headers(admin_token)
    ).json()
    assert [(item['name'], item['version']) for item in second['items']] == [('beta', 1)]
    assert second['next_cursor'] is None

    filtered = client.get('/v1/golden-sets', params={'name': 'beta'}, headers=_headers(admin_token)).json()
    assert [item['name'] for item in filtered['items']] == ['beta']
    bad = client.get('/v1/golden-sets', params={'cursor': 'garbage'}, headers=_headers(admin_token))
    assert bad.status_code == 400
    assert bad.json()['code'] == 'invalid_cursor'
