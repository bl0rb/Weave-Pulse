import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, event, select, update

from app import cli
from app.api.reports import MAX_ACTIVE_REPORTS
from app.core.db import SessionLocal, engine
from app.models.models import ApiToken, EvalReport, GoldenSetCase
from app.worker import run_maintenance
from tests.conftest import INSTALLATION, client, make_token, new_uuid
from tests.test_eval_runs import (  # noqa: F401
    _headers,
    clock,
    completed_run,
    create_golden_set,
    start_run,
    token,
    weave,
)

NOT_FOUND = {'code': 'report_not_found', 'detail': 'Report not found or expired'}


@pytest.fixture
def run(weave, token):  # noqa: F811
    create_golden_set(token)
    return completed_run(token)


def share(token: str, run_id: str, **body):  # noqa: F811
    return client.post(f'/v1/eval/runs/{run_id}/reports', json=body, headers=_headers(token))


def shared(token: str, run_id: str, **body) -> dict:  # noqa: F811
    response = share(token, run_id, **body)
    assert response.status_code == 201, response.text
    return response.json()


def read(link: str):
    return client.get('/v1/report', headers=_headers(link))


def test_a_shared_report_opens_without_a_pulse_token(token, run):  # noqa: F811
    link = shared(token, run['run_id'])
    response = read(link['token'])
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-store'
    report = response.json()
    assert report['metrics'] == run['metrics']
    assert report['comparison'] is None
    assert [(case['query_id'], case['question'], case['outcome_matched']) for case in report['cases']] == [
        ('q1', 'Frage eins', True), ('q2', 'Frage zwei', True),
    ]
    assert report['cases'][0]['metrics']['chat']['hit@1'] == 1.0
    lifetime = datetime.fromisoformat(link['expires_at']) - datetime.fromisoformat(link['created_at'])
    assert timedelta(days=29, hours=23) < lifetime < timedelta(days=30, minutes=1)


def test_a_report_names_no_sources_answers_or_internal_ids(token, run):  # noqa: F811
    text = read(shared(token, run['run_id'])['token']).text
    answer_ids = [result['answer_id'] for result in run['results']]
    assert all(answer_ids)
    for hidden in (*answer_ids, run['run_id'], INSTALLATION, 'line-1', 'doc-line-1', 'ranked_ids', 'chat_sources'):
        assert hidden not in text


def test_a_report_shows_the_comparison_per_question(weave, token, run):  # noqa: F811
    weave.set_case('Frage eins', ['line-9'])
    candidate = completed_run(token, baseline_id=run['run_id'])
    report = read(shared(token, candidate['run_id'])['token']).json()
    assert report['result'] == report['comparison']['result'] == 'regression'
    assert [case['comparison'] for case in report['cases']] == ['regressed', 'unchanged']
    assert 'cases' not in report['comparison'] and 'baseline_id' not in report['comparison']


def test_only_the_hash_of_a_link_is_stored(token, run):  # noqa: F811
    link = shared(token, run['run_id'])
    listed = client.get(f'/v1/eval/runs/{run["run_id"]}/reports', headers=_headers(token)).json()
    assert listed == {'items': [{key: link[key] for key in ('id', 'created_at', 'expires_at')}]}
    with SessionLocal() as db:
        assert link['token'] not in json.dumps([row.token_sha256 for row in db.scalars(select(EvalReport))])


def test_revoked_expired_and_unknown_links_look_the_same(token, run):  # noqa: F811
    revoked, expired = shared(token, run['run_id']), shared(token, run['run_id'], expires_days=1)
    assert client.delete(f'/v1/eval/reports/{revoked["id"]}', headers=_headers(token)).status_code == 204
    assert client.delete(f'/v1/eval/reports/{revoked["id"]}', headers=_headers(token)).status_code == 404
    with SessionLocal() as db:
        db.execute(update(EvalReport).values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
        db.commit()
    for link in (revoked['token'], expired['token'], 'report_unknown', token):
        response = read(link)
        assert (response.status_code, response.json()) == (404, NOT_FOUND)
    assert client.get('/v1/report').status_code == 404
    listed = client.get(f'/v1/eval/runs/{run["run_id"]}/reports', headers=_headers(token)).json()
    assert listed == {'items': []}
    with SessionLocal() as db:
        run_maintenance(db)
        assert db.scalars(select(EvalReport)).all() == []


def test_a_link_opens_nothing_but_its_report(token, run):  # noqa: F811
    link = shared(token, run['run_id'])['token']
    for path in ('/v1/me', '/v1/eval/runs', f'/v1/eval/runs/{run["run_id"]}', '/v1/golden-sets', '/v1/answers'):
        assert client.get(path, headers=_headers(link)).status_code == 401


@pytest.mark.parametrize('scopes', [('eval:run',), ('quality:admin',), ('analytics:read',)])
def test_sharing_needs_both_rights(token, run, scopes):  # noqa: F811
    link = shared(token, run['run_id'])
    other = make_token(scopes, allowed_collections=('service',))
    path = f'/v1/eval/runs/{run["run_id"]}/reports'
    assert share(other, run['run_id']).status_code == 403
    assert client.get(path, headers=_headers(other)).status_code == 403
    assert client.delete(f'/v1/eval/reports/{link["id"]}', headers=_headers(other)).status_code == 403


@pytest.mark.parametrize(
    'limits', [{'allowed_collections': ('hr',)}, {'tenant_id': 'other'}, {'installation_id': 'weave-eu-02'}]
)
def test_runs_a_token_cannot_see_cannot_be_shared(token, run, limits):  # noqa: F811
    link = shared(token, run['run_id'])
    other = make_token(('eval:run', 'quality:admin'), **{'allowed_collections': ('service',), **limits})
    assert share(other, run['run_id']).status_code == 404
    path = f'/v1/eval/runs/{run["run_id"]}/reports'
    assert client.get(path, headers=_headers(other)).status_code == 404
    assert client.delete(f'/v1/eval/reports/{link["id"]}', headers=_headers(other)).status_code == 404
    assert read(link['token']).status_code == 200


def test_only_completed_runs_can_be_shared(weave, token):  # noqa: F811
    create_golden_set(token)
    response = share(token, start_run(token))
    assert (response.status_code, response.json()['code']) == (409, 'run_not_completed')
    assert share(token, new_uuid()).status_code == 404


@pytest.mark.parametrize('days', [0, 91])
def test_the_lifetime_is_limited(token, run, days):  # noqa: F811
    assert share(token, run['run_id'], expires_days=days).status_code == 422


def test_deleting_the_golden_set_ends_its_reports(token, run):  # noqa: F811
    link = shared(token, run['run_id'])
    path = f'/v1/golden-sets/{run["golden_set"]}/{run["version"]}'
    assert client.delete(path, headers=_headers(token)).status_code == 204
    assert read(link['token']).status_code == 404
    with SessionLocal() as db:
        assert db.scalars(select(EvalReport)).all() == []


def test_revoking_a_token_ends_the_links_it_created(token, run, capsys):  # noqa: F811
    link = shared(token, run['run_id'])
    other = make_token(('eval:run', 'quality:admin'), allowed_collections=('service',))
    kept = shared(other, run['run_id'])
    with SessionLocal() as db:
        creator = db.scalar(select(EvalReport.created_by_token_id).where(EvalReport.id == uuid.UUID(link['id'])))
        assert db.get(ApiToken, creator) is not None
    assert cli.main(['revoke-token', '--id', str(creator)]) == 0
    assert 'removed 1 report links' in capsys.readouterr().out
    assert read(link['token']).status_code == 404
    assert read(kept['token']).status_code == 200


def test_questions_without_stable_sources_have_no_scores(weave, token):  # noqa: F811
    weave.search_lineage = False
    create_golden_set(token)
    report = read(shared(token, completed_run(token)['run_id'])['token']).json()
    assert [list(case['metrics']) for case in report['cases']] == [['chat'], ['chat']]


def test_reading_a_report_leaves_out_the_stored_sources(token, run):  # noqa: F811
    link = shared(token, run['run_id'])
    statements = []

    def record(connection, cursor, statement, *_):
        statements.append(statement)

    event.listen(engine, 'before_cursor_execute', record)
    try:
        assert read(link['token']).status_code == 200
    finally:
        event.remove(engine, 'before_cursor_execute', record)
    assert any('FROM eval_results' in statement for statement in statements)
    assert not any('search_hits' in statement or 'chat_sources' in statement for statement in statements)


def test_a_report_without_its_questions_is_gone(token, run):  # noqa: F811
    link = shared(token, run['run_id'])
    with SessionLocal() as db:
        db.execute(delete(GoldenSetCase))
        db.commit()
    assert read(link['token']).status_code == 404


def test_the_number_of_active_links_is_limited(token, run):  # noqa: F811
    links = [shared(token, run['run_id']) for _ in range(MAX_ACTIVE_REPORTS)]
    response = share(token, run['run_id'])
    assert (response.status_code, response.json()['code']) == (409, 'too_many_reports')
    client.delete(f'/v1/eval/reports/{links[0]["id"]}', headers=_headers(token))
    shared(token, run['run_id'])
