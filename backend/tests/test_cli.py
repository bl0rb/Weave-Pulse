import pytest
from sqlalchemy import select

from app import cli
from app.core.auth import Principal, hash_token
from app.core.db import SessionLocal
from app.models.models import ApiToken
from tests.conftest import client, load_fixture, post_event


def _raw_token(output: str) -> str:
    return output.strip().splitlines()[-1].rsplit(' ', 1)[-1]


def test_create_list_and_revoke_token(capsys):
    assert cli.main([
        'create-token', '--label', 'weave-eu-01 relay', '--tenant', 'demo', '--installation', 'weave-eu-01',
        '--scope', 'events:write',
    ]) == 0
    raw = _raw_token(capsys.readouterr().out)
    with SessionLocal() as db:
        token = db.scalar(select(ApiToken))
        assert token.token_sha256 == hash_token(raw)
        assert raw not in (token.token_sha256, token.label)
        assert token.scopes == ['events:write']
    assert post_event(client, raw, load_fixture('answer_completed')).status_code == 202

    assert cli.main(['list-tokens', '--tenant', 'demo']) == 0
    listing = capsys.readouterr().out
    assert str(token.id) in listing and raw not in listing

    assert cli.main(['revoke-token', '--id', str(token.id)]) == 0
    assert post_event(client, raw, load_fixture('answer_failed')).status_code == 401


def test_reader_token_with_collections(capsys):
    assert cli.main([
        'create-token', '--label', 'portal', '--tenant', 'demo', '--scope', 'analytics:read',
        '--scope', 'answers:read', '--collection', 'service', '--collection', 'billing', '--expires-days', '30',
    ]) == 0
    with SessionLocal() as db:
        token = db.scalar(select(ApiToken))
        assert token.installation_id is None
        assert token.allowed_collections == ['billing', 'service']
        assert token.expires_at is not None


@pytest.mark.parametrize(
    'tenant, installation', [('demo', ''), ('demo', '  '), ('', 'weave-eu-01'), ('  ', 'weave-eu-01')]
)
def test_blank_tenant_or_installation_is_refused(capsys, tenant, installation):
    assert cli.main([
        'create-token', '--label', 'x', '--tenant', tenant, '--installation', installation, '--scope', 'answers:read',
    ]) == 1
    assert 'must not be empty' in capsys.readouterr().err
    with SessionLocal() as db:
        assert db.scalar(select(ApiToken)) is None


def test_writer_token_requires_installation(capsys):
    assert cli.main(['create-token', '--label', 'x', '--tenant', 'demo', '--scope', 'events:write']) == 1
    assert 'installation' in capsys.readouterr().err


@pytest.mark.parametrize('days', ['0', '-1'])
def test_token_lifetime_below_one_day_is_refused(capsys, days):
    arguments = ['create-token', '--label', 'x', '--tenant', 'demo', '--scope', 'analytics:read', '--expires-days']
    assert cli.main([*arguments, days]) == 1
    assert 'expires_days' in capsys.readouterr().err
    with SessionLocal() as db:
        assert db.scalar(select(ApiToken)) is None


def test_revoke_unknown_token(capsys):
    assert cli.main(['revoke-token', '--id', 'not-a-uuid']) == 1
    assert cli.main(['revoke-token', '--id', '00000000-0000-0000-0000-000000000000']) == 1


def test_reader_sees_answer_only_with_all_collections():
    def principal(collections):
        return Principal(
            token_id=None, tenant_id='demo', installation_id=None, scopes=frozenset({'answers:read'}),
            allowed_collections=frozenset(collections),
        )

    assert principal({'service', 'billing'}).can_read_scope(['service'])
    assert principal({'service', 'billing'}).can_read_scope(['service', 'billing'])
    assert not principal({'service'}).can_read_scope(['service', 'billing'])
    assert not principal(set()).can_read_scope(['service'])
    assert not principal({'service'}).can_read_scope([])
    assert principal({'service'}).can_read_installation('weave-eu-01')
