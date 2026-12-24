from app.core.config import settings
from tests.conftest import INSTALLATION, client, drain_jobs, load_fixture, make_token, post_event


def _me(token: str):
    return client.get('/v1/me', headers={'Authorization': f'Bearer {token}'})


def test_me_requires_a_credential():
    assert client.get('/v1/me').status_code == 401
    assert _me('pulse_unknown').status_code == 401


def test_me_reports_scopes_collections_and_installation_of_an_installation_token():
    token = make_token(('analytics:read', 'answers:read'), allowed_collections=('service', 'billing'), expires_days=7)

    body = _me(token).json()

    assert body['tenant_id'] == 'demo'
    assert body['installation_id'] == INSTALLATION
    assert body['scopes'] == ['analytics:read', 'answers:read']
    assert body['allowed_collections'] == ['billing', 'service']
    assert body['installations'] == [INSTALLATION]
    assert body['eval_targets'] == []
    assert body['label'] == 'test'
    assert body['expires_at'].endswith('Z')
    assert body['min_group_size'] == settings.min_group_size
    assert token not in str(body)


def test_reader_without_installation_sees_installations_of_visible_answers(monkeypatch):
    writer = make_token()
    assert post_event(client, writer, load_fixture('answer_completed')).status_code == 202
    drain_jobs()
    other_tenant_writer = make_token(tenant_id='other', installation_id='weave-other')
    foreign = load_fixture('answer_failed')
    foreign.update(tenant_id='other', installation_id='weave-other')
    assert post_event(client, other_tenant_writer, foreign).status_code == 202
    drain_jobs()
    monkeypatch.setattr(
        settings,
        'weave_targets',
        {'weave-eval-01': {'tenant_id': 'demo', 'base_url': 'http://weave', 'token_env': 'X'}},
    )

    reader = make_token(('answers:read',), installation_id=None, allowed_collections=('service',))
    assert _me(reader).json()['installations'] == [INSTALLATION]
    assert _me(reader).json()['eval_targets'] == []

    no_collections = make_token(('answers:read',), installation_id=None)
    assert _me(no_collections).json()['installations'] == []

    evaluator = make_token(('eval:run',), installation_id=None, allowed_collections=('service',))
    assert _me(evaluator).json()['installations'] == [INSTALLATION, 'weave-eval-01']
    assert _me(evaluator).json()['eval_targets'] == ['weave-eval-01']


def test_installation_token_sees_only_its_own_eval_target(monkeypatch):
    monkeypatch.setattr(
        settings,
        'weave_targets',
        {
            INSTALLATION: {'tenant_id': 'demo', 'base_url': 'http://a', 'token_env': 'A'},
            'weave-eu-02': {'tenant_id': 'demo', 'base_url': 'http://b', 'token_env': 'B'},
        },
    )
    token = make_token(('eval:run',))
    body = _me(token).json()
    assert body['installations'] == [INSTALLATION]
    assert body['eval_targets'] == [INSTALLATION]


def test_eval_targets_of_other_tenants_are_not_disclosed(monkeypatch):
    monkeypatch.setattr(
        settings,
        'weave_targets',
        {
            'weave-own': {'tenant_id': 'demo', 'base_url': 'http://a', 'token_env': 'A'},
            'weave-foreign': {'tenant_id': 'other', 'base_url': 'http://b', 'token_env': 'B'},
            'weave-untagged': {'base_url': 'http://c', 'token_env': 'C'},
        },
    )
    body = _me(make_token(('eval:run',), installation_id=None, allowed_collections=('service',))).json()
    assert body['installations'] == ['weave-own']
    assert body['eval_targets'] == ['weave-own']


def test_expired_token_is_rejected():
    token = make_token(('analytics:read',), expires_days=-1)
    assert _me(token).status_code == 401
