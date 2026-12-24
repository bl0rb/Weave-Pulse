from datetime import datetime, timezone

from sqlalchemy import func, select

from app import cli
from app.core.db import SessionLocal
from app.models.models import Answer, AnswerContent, EventInbox, FeedbackHistory, GoldenSet, ProcessingJob
from app.services.demo_seed import demo_events, seed_demo
from tests.conftest import client, make_token

NOW = datetime(2026, 12, 22, 12, 30, tzinfo=timezone.utc)


def _count(model, *where) -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(model).where(*where))


def _seed(**overrides):
    options = dict(
        tenant_id='demo', installation_id='weave-demo-01', days=6, answers_per_day=12, random_seed=3,
        process=True, golden_set=True, now=NOW,
    )
    options.update(overrides)
    return seed_demo(SessionLocal, **options)


def test_demo_events_are_deterministic_and_never_in_the_future():
    first, answers = demo_events(
        tenant_id='demo', installation_id='weave-demo-01', days=6, answers_per_day=12, now=NOW, random_seed=3
    )
    again, _ = demo_events(
        tenant_id='demo', installation_id='weave-demo-01', days=6, answers_per_day=12, now=NOW, random_seed=3
    )
    assert first == again
    assert answers > 0
    assert all(event['occurred_at'] <= '2026-12-22T12:00:00Z' for event in first)
    assert {event['event_name'] for event in first} >= {'weave.answer.completed', 'weave.feedback.upserted'}


def test_seed_goes_through_ingest_and_projection():
    report = _seed()

    assert report.rejected == []
    assert report.statuses == {'accepted': report.events}
    assert report.processed == report.events
    assert _count(EventInbox) == report.events
    assert _count(EventInbox, EventInbox.transport != 'seed') == 0
    assert _count(ProcessingJob, ProcessingJob.status != 'done') == 0
    assert _count(Answer) == report.answers
    assert _count(Answer, Answer.status == 'completed') > 0
    assert _count(FeedbackHistory) > 0
    assert _count(AnswerContent) > 0
    assert _count(GoldenSet) == 1

    reader = make_token(('answers:read',), installation_id=None, allowed_collections=('service', 'billing', 'hr', 'it'))
    listed = client.get('/v1/answers', params={'limit': 5}, headers={'Authorization': f'Bearer {reader}'})
    assert listed.status_code == 200
    assert len(listed.json()['items']) == 5


def test_reseeding_the_same_hour_is_idempotent():
    first = _seed()
    second = _seed()

    assert second.statuses == {'duplicate': first.events}
    assert second.processed == 0
    assert _count(Answer) == first.answers
    assert second.golden_set.endswith('(HTTP 200)')


def test_seed_without_processing_leaves_jobs_for_the_worker():
    report = _seed(process=False, golden_set=False)

    assert report.processed == 0
    assert _count(ProcessingJob, ProcessingJob.status == 'pending') == report.events
    assert _count(Answer) == 0
    assert _count(GoldenSet) == 0


def test_cli_seed_demo(capsys):
    assert cli.main(['seed-demo', '--days', '2', '--answers-per-day', '3', '--skip-golden-set']) == 0
    output = capsys.readouterr().out
    assert 'for demo/weave-demo-01' in output
    assert 'processed' in output
    assert _count(Answer) > 0


def test_cli_seed_demo_rejects_empty_ranges(capsys):
    assert cli.main(['seed-demo', '--days', '0']) == 1
    assert 'at least 1' in capsys.readouterr().err
