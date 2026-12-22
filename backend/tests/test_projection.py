import json
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, update

from app import cli
from app.core.config import settings
from app.core.crypto import decrypt_content
from app.core.db import SessionLocal
from app.models.models import (
    Answer,
    AnswerContent,
    AnswerMetadata,
    AnswerSource,
    ErasureMarker,
    EvalResult,
    EvalRun,
    EventInbox,
    FeedbackHistory,
    GoldenSet,
    GoldenSetCase,
    ProcessingJob,
)
from app.services import projection
from app.services.event_validation import ERASURE_EVENT
from app.services.projection import (
    mark_benchmark_answers,
    orphan_pending_feedback,
    purge_expired_content,
    purge_expired_inbox_content,
)
from app.worker import process_next_job, run_maintenance
from tests.conftest import client, drain_jobs, load_fixture, new_uuid, post_event

ANSWER_ID = '857f90ed-11df-45a3-bdb7-2e961106d318'


def _send(token, envelope) -> str:
    response = post_event(client, token, envelope)
    assert response.status_code in (200, 202), response.text
    return response.json()['status']


def _feedback(revision: int, *, rating: str | None = 'helpful', deleted: bool = False, occurred_minute: int = 35):
    envelope = load_fixture('feedback_deleted' if deleted else 'feedback_upserted')
    envelope['event_id'] = new_uuid()
    envelope['occurred_at'] = f'2026-12-21T10:{occurred_minute:02d}:00Z'
    envelope['data'] = {'revision': revision}
    if not deleted:
        envelope['data'].update(rating=rating, reason_code=None)
    return envelope


def _answer(db) -> Answer:
    return db.scalar(select(Answer).where(Answer.answer_id == uuid.UUID(ANSWER_ID)))


def _full_completed(answer_id: str = ANSWER_ID) -> dict:
    envelope = load_fixture('answer_completed')
    envelope['event_id'] = new_uuid()
    envelope['answer_id'] = answer_id
    envelope['profile'] = 'full'
    envelope['data']['content'] = {
        'question': 'Wie ändere ich meine Lieferadresse?',
        'answer': 'Im Kundenkonto unter Adressen.',
        'passages': [{'citation_id': 'c-3', 'source_job_id': 'job-42', 'text': 'Adressen im Kundenkonto'}],
    }
    return envelope


def test_completed_answer_is_projected(writer_token):
    _send(writer_token, load_fixture('answer_completed'))
    assert drain_jobs() == 1
    with SessionLocal() as db:
        answer = _answer(db)
        assert answer.status == 'completed'
        assert answer.outcome == 'answered'
        assert answer.channel == 'chat_stream'
        assert answer.bot_id == 'service-assistant'
        assert answer.index_version == 'idx-42'
        assert answer.duration_ms == 1842 and answer.ttft_ms == 348
        assert answer.retrieval_result_count == 1 and answer.retrieval_scorer == 'reranker-a'
        assert answer.collection_scope == ['service']
        assert [item.collection for item in answer.collections] == ['service']
        assert (answer.source_count, answer.cited_source_count) == (1, 1)
        assert answer.occurred_at.replace(tzinfo=timezone.utc) == datetime(2026, 12, 21, 10, 30, tzinfo=timezone.utc)
        assert not answer.conflict and not answer.is_benchmark
        source = answer.sources[0]
        assert (source.lineage_id, source.citation_id, source.rank, source.cited) == ('line-17', 'c-3', 1, True)
        assert source.source_metadata == {'document_type': 'faq', 'tags': ['premium']}
        inbox = db.scalar(select(EventInbox))
        assert inbox.status == 'processed' and inbox.payload is None
        assert db.scalar(select(ProcessingJob)) is None


def test_failed_and_cancelled_answers_are_projected(writer_token):
    _send(writer_token, load_fixture('answer_failed'))
    _send(writer_token, load_fixture('answer_cancelled'))
    drain_jobs()
    with SessionLocal() as db:
        statuses = {answer.status: answer for answer in db.scalars(select(Answer))}
        assert statuses['failed'].error_code == 'timeout' and statuses['failed'].stage == 'generation'
        assert statuses['failed'].outcome is None
        assert statuses['cancelled'].stage == 'stream'


def test_second_terminal_event_is_a_conflict_counted_once(writer_token):
    _send(writer_token, load_fixture('answer_completed'))
    failed = load_fixture('answer_failed')
    failed['answer_id'] = ANSWER_ID
    _send(writer_token, failed)
    _send(writer_token, load_fixture('forward_compatible_minor'))
    drain_jobs()
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Answer)) == 1
        answer = _answer(db)
        assert answer.status == 'completed'
        assert answer.conflict is True
        expected = [failed['event_id'], load_fixture('forward_compatible_minor')['event_id']]
        assert sorted(answer.conflict_event_ids) == sorted(expected)
        assert db.scalar(select(func.count()).select_from(AnswerSource)) == 1
        statuses = sorted(db.scalars(select(EventInbox.status)))
        assert statuses == ['conflict', 'conflict', 'processed']


def test_feedback_before_answer_is_parked_then_attached(writer_token):
    _send(writer_token, load_fixture('feedback_upserted'))
    drain_jobs()
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Answer)) == 0
        assert db.scalar(select(FeedbackHistory)).state == 'pending'

    _send(writer_token, load_fixture('answer_completed'))
    drain_jobs()
    with SessionLocal() as db:
        answer = _answer(db)
        assert (answer.feedback_rating, answer.feedback_revision) == ('helpful', 1)
        assert db.scalar(select(FeedbackHistory)).state == 'attached'
        assert db.scalar(select(func.count()).select_from(Answer)) == 1


@pytest.mark.parametrize('order', [(1, 2, 3), (3, 1, 2), (2, 3, 1), (3, 2, 1)])
def test_highest_revision_wins_in_any_order(writer_token, order):
    _send(writer_token, load_fixture('answer_completed'))
    events = {
        1: _feedback(1, rating='helpful', occurred_minute=35),
        2: _feedback(2, rating='wrong', occurred_minute=36),
        3: _feedback(3, deleted=True, occurred_minute=37),
    }
    for revision in order:
        _send(writer_token, events[revision])
        drain_jobs()
    with SessionLocal() as db:
        answer = _answer(db)
        assert answer.feedback_revision == 3
        assert answer.feedback_rating is None
        assert sorted(db.scalars(select(FeedbackHistory.revision))) == [1, 2, 3]


def test_rerating_after_delete_continues_counter(writer_token):
    _send(writer_token, load_fixture('answer_completed'))
    for envelope in (_feedback(1), _feedback(2, deleted=True), _feedback(3, rating='outdated')):
        _send(writer_token, envelope)
    drain_jobs()
    with SessionLocal() as db:
        answer = _answer(db)
        assert (answer.feedback_rating, answer.feedback_revision) == ('outdated', 3)


def test_lower_revision_after_answer_does_not_reset(writer_token):
    _send(writer_token, _feedback(2, rating='wrong'))
    _send(writer_token, load_fixture('answer_completed'))
    drain_jobs()
    _send(writer_token, _feedback(1, rating='helpful'))
    drain_jobs()
    with SessionLocal() as db:
        assert (_answer(db).feedback_rating, _answer(db).feedback_revision) == ('wrong', 2)


def test_same_revision_with_other_event_is_isolated(writer_token):
    _send(writer_token, load_fixture('answer_completed'))
    _send(writer_token, _feedback(1, rating='helpful'))
    drain_jobs()
    _send(writer_token, _feedback(1, rating='wrong'))
    drain_jobs()
    with SessionLocal() as db:
        assert _answer(db).feedback_rating == 'helpful'
        assert db.scalar(select(func.count()).select_from(FeedbackHistory)) == 1
        assert 'conflict' in set(db.scalars(select(EventInbox.status)))


def test_reused_feedback_revisions_mark_the_answer_as_conflicting(writer_token):
    _send(writer_token, load_fixture('answer_completed'))
    for revision in (1, 2):
        _send(writer_token, _feedback(revision, rating='helpful'))
    drain_jobs()
    with SessionLocal() as db:
        assert (_answer(db).conflict, _answer(db).conflict_event_ids) == (False, [])
    reused = [_feedback(1, rating='wrong'), _feedback(2, deleted=True)]
    for envelope in reused:
        _send(writer_token, envelope)
    drain_jobs()
    with SessionLocal() as db:
        answer = _answer(db)
        assert answer.conflict is True
        assert sorted(answer.conflict_event_ids) == sorted(envelope['event_id'] for envelope in reused)
        assert (answer.feedback_rating, answer.feedback_revision) == ('helpful', 2)


def test_pending_feedback_is_orphaned_after_ttl_and_attached_if_answer_arrives(writer_token):
    _send(writer_token, load_fixture('feedback_upserted'))
    drain_jobs()
    with SessionLocal() as db:
        assert orphan_pending_feedback(db) == 0
        later = datetime.now(timezone.utc) + timedelta(hours=settings.pending_feedback_ttl_hours, minutes=1)
        assert orphan_pending_feedback(db, later) == 1
        db.commit()
        assert db.scalar(select(FeedbackHistory)).state == 'orphaned'

    _send(writer_token, load_fixture('answer_completed'))
    drain_jobs()
    with SessionLocal() as db:
        assert db.scalar(select(FeedbackHistory)).state == 'attached'
        assert _answer(db).feedback_rating == 'helpful'


def test_content_is_stored_encrypted(writer_token):
    envelope = _full_completed()
    _send(writer_token, envelope)
    with SessionLocal() as db:
        inbox = db.scalar(select(EventInbox))
        assert 'content' not in inbox.payload['data']
        assert 'Lieferadresse' not in inbox.content_encrypted
    drain_jobs()
    with SessionLocal() as db:
        rows = {row.kind: row for row in db.scalars(select(AnswerContent))}
        assert set(rows) == {'question', 'answer', 'passages'}
        assert 'Lieferadresse' not in rows['question'].ciphertext
        assert decrypt_content(rows['question'].ciphertext) == envelope['data']['content']['question']
        assert decrypt_content(rows['passages'].ciphertext)[0]['citation_id'] == 'c-3'
        assert rows['answer'].expires_at is not None
        assert db.scalar(select(EventInbox)).content_encrypted is None


def test_feedback_text_is_stored_per_revision(writer_token):
    _send(writer_token, load_fixture('feedback_full_content'))
    drain_jobs()
    with SessionLocal() as db:
        row = db.scalar(select(AnswerContent))
        assert (row.kind, row.feedback_revision) == ('feedback_text', 1)
        assert decrypt_content(row.ciphertext) == 'Adresse fehlt'


def test_expired_content_is_purged(writer_token):
    _send(writer_token, _full_completed())
    drain_jobs()
    with SessionLocal() as db:
        assert purge_expired_content(db) == 0
        later = datetime.now(timezone.utc) + timedelta(days=settings.content_retention_days, minutes=1)
        assert purge_expired_content(db, later) == 3
        db.commit()


def test_erasure_all_after_delivery_removes_everything(writer_token):
    _send(writer_token, _full_completed())
    _send(writer_token, load_fixture('feedback_full_content'))
    _send(writer_token, _feedback(2, rating='wrong'))
    drain_jobs()
    _send(writer_token, load_fixture('erasure_requested'))
    drain_jobs()
    with SessionLocal() as db:
        for model in (Answer, AnswerMetadata, AnswerSource, AnswerContent, FeedbackHistory):
            assert db.scalar(select(func.count()).select_from(model)) == 0
        marker = db.scalar(select(ErasureMarker))
        assert marker.applied_at is not None
        assert all(row.payload is None and row.content_encrypted is None for row in db.scalars(select(EventInbox)))
        assert all(row.content_hash for row in db.scalars(select(EventInbox)))

    assert _send(writer_token, _full_completed()) == 'suppressed'
    assert _send(writer_token, load_fixture('feedback_full_content')) == 'suppressed'
    drain_jobs()
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Answer)) == 0


def test_erasure_before_delivery_wins(writer_token):
    assert _send(writer_token, load_fixture('erasure_requested')) == 'accepted'
    assert _send(writer_token, load_fixture('answer_completed')) == 'suppressed'
    assert _send(writer_token, load_fixture('feedback_upserted')) == 'suppressed'
    drain_jobs()
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Answer)) == 0
        assert db.scalar(select(func.count()).select_from(FeedbackHistory)) == 0
        assert db.scalar(select(ErasureMarker)).applied_at is not None


def test_erasure_processed_before_earlier_accepted_event(writer_token):
    _send(writer_token, load_fixture('answer_completed'))
    _send(writer_token, load_fixture('erasure_requested'))
    with SessionLocal() as db:
        jobs = list(db.scalars(select(ProcessingJob).order_by(ProcessingJob.id)))
        jobs[0].available_at = datetime.now(timezone.utc) + timedelta(minutes=5)
        db.commit()
    drain_jobs()
    with SessionLocal() as db:
        for job in db.scalars(select(ProcessingJob)):
            job.available_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
    drain_jobs()
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Answer)) == 0
        assert sorted(db.scalars(select(EventInbox.status))) == ['processed', 'suppressed']


def test_erasure_content_keeps_answer_but_drops_texts(writer_token):
    _send(writer_token, _full_completed())
    drain_jobs()
    erasure = load_fixture('erasure_requested')
    erasure['data'] = {'scope': 'content'}
    _send(writer_token, erasure)
    drain_jobs()
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(AnswerContent)) == 0
        answer = _answer(db)
        assert answer.content_erased_at is not None
        assert answer.sources

    assert _send(writer_token, load_fixture('feedback_full_content')) == 'accepted'
    drain_jobs()
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(AnswerContent)) == 0
        assert _answer(db).feedback_rating == 'helpful'


def test_erasure_of_content_before_the_answer_marks_the_answer_erased(writer_token):
    erasure = load_fixture('erasure_requested')
    erasure['data'] = {'scope': 'content'}
    _send(writer_token, erasure)
    drain_jobs()
    _send(writer_token, _full_completed())
    drain_jobs()
    with SessionLocal() as db:
        answer = _answer(db)
        assert answer.content_erased_at is not None
        assert db.scalar(select(func.count()).select_from(AnswerContent)) == 0


def test_terminal_without_content_erasure_is_not_marked_erased(writer_token):
    _send(writer_token, _full_completed())
    drain_jobs()
    with SessionLocal() as db:
        assert _answer(db).content_erased_at is None


def _eval_result_for(answer_id: str) -> None:
    with SessionLocal() as db:
        golden_set = GoldenSet(tenant_id='demo', name='service-de', version=1, k_values=[1, 3], content_hash='0' * 64)
        case = GoldenSetCase(position=0, query_id='service-017', question='q', case_hash='1' * 64)
        golden_set.cases = [case]
        run = EvalRun(
            tenant_id='demo', installation_id='weave-eu-01', bot_id='service-assistant', golden_set=golden_set
        )
        db.add(run)
        db.flush()
        db.add(EvalResult(run_id=run.id, case_id=case.id, query_id='service-017', case_hash='1' * 64,
                          status='completed', answer_id=uuid.UUID(answer_id)))
        db.commit()


def test_answer_returned_by_eval_run_is_benchmark(writer_token):
    _eval_result_for(ANSWER_ID)
    _send(writer_token, load_fixture('answer_completed'))
    drain_jobs()
    with SessionLocal() as db:
        assert _answer(db).is_benchmark is True


def test_mark_benchmark_answers(writer_token):
    _send(writer_token, load_fixture('answer_completed'))
    drain_jobs()
    with SessionLocal() as db:
        assert mark_benchmark_answers(db, 'demo', 'weave-eu-01', [uuid.UUID(ANSWER_ID)]) == 1
        assert mark_benchmark_answers(db, 'demo', 'other', [uuid.UUID(ANSWER_ID)]) == 0
        db.commit()
        assert _answer(db).is_benchmark is True


def test_failing_job_is_retried_then_failed(writer_token, monkeypatch):
    _send(writer_token, load_fixture('answer_completed'))

    def broken(*args, **kwargs):
        raise RuntimeError('boom')

    monkeypatch.setattr('app.worker.project_inbox_event', broken)
    monkeypatch.setattr(settings, 'job_max_attempts', 2)
    with SessionLocal() as db:
        assert process_next_job(db) is True
        job = db.scalar(select(ProcessingJob))
        db.refresh(job)
        assert (job.status, job.attempts, job.last_error) == ('pending', 1, 'RuntimeError')
        assert process_next_job(db) is False
        job.available_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
        assert process_next_job(db) is True
        db.refresh(job)
        assert (job.status, job.attempts) == ('failed', 2)
        assert db.scalar(select(EventInbox)).status == 'failed'
        assert db.scalar(select(EventInbox)).payload is not None


def _fail_all_attempts(db, monkeypatch, attempts: int) -> None:
    def broken(*args, **kwargs):
        raise RuntimeError('boom')

    with monkeypatch.context() as patched:
        patched.setattr('app.worker.project_inbox_event', broken)
        for _ in range(attempts):
            db.execute(update(ProcessingJob).values(available_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
            db.commit()
            assert process_next_job(db) is True


@pytest.mark.parametrize('scope', ['all', 'content'])
def test_erasure_is_retried_until_it_is_applied(writer_token, monkeypatch, caplog, scope):
    _send(writer_token, _full_completed())
    drain_jobs()
    erasure = load_fixture('erasure_requested')
    erasure['data'] = {'scope': scope}
    _send(writer_token, erasure)
    with SessionLocal() as db, caplog.at_level(logging.ERROR, logger='app.worker'):
        _fail_all_attempts(db, monkeypatch, settings.job_max_attempts + 12)
        job = db.scalar(select(ProcessingJob))
        assert (job.status, job.attempts) == ('pending', settings.job_max_attempts + 12)
        delay = job.available_at.replace(tzinfo=timezone.utc) - datetime.now(timezone.utc)
        assert timedelta(seconds=settings.job_retry_max_seconds - 60) < delay
        assert delay <= timedelta(seconds=settings.job_retry_max_seconds)
        assert db.scalar(select(EventInbox.status).where(EventInbox.event_name == ERASURE_EVENT)) == 'pending'
        assert f"erasure {erasure['event_id']} not applied" in caplog.text

        job.available_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
        assert process_next_job(db) is True
        assert db.scalar(select(func.count()).select_from(AnswerContent)) == 0
        assert db.scalar(select(func.count()).select_from(Answer)) == (0 if scope == 'all' else 1)
        assert db.scalar(select(ErasureMarker)).applied_at is not None


def test_maintenance_reopens_only_failed_erasures(writer_token):
    _send(writer_token, load_fixture('answer_completed'))
    drain_jobs()
    _send(writer_token, load_fixture('answer_failed'))
    _send(writer_token, load_fixture('erasure_requested'))
    with SessionLocal() as db:
        db.execute(update(ProcessingJob).values(status='failed', finished_at=datetime.now(timezone.utc)))
        db.execute(update(EventInbox).where(EventInbox.status == 'pending').values(status='failed'))
        db.commit()
        run_maintenance(db)
    assert drain_jobs() == 1
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Answer)) == 0
        assert db.scalar(select(ErasureMarker)).applied_at is not None
        assert db.scalar(select(ProcessingJob)).status == 'failed'


def test_failed_events_are_projected_after_a_retry(writer_token, monkeypatch, caplog, capsys):
    envelope = load_fixture('answer_completed')
    _send(writer_token, envelope)
    with SessionLocal() as db, caplog.at_level(logging.ERROR, logger='app.worker'):
        _fail_all_attempts(db, monkeypatch, settings.job_max_attempts)
    assert f"event {envelope['event_id']} not processed after {settings.job_max_attempts} attempts" in caplog.text
    assert _send(writer_token, envelope) == 'duplicate'
    assert drain_jobs() == 0

    assert cli.main(['retry-failed-events']) == 0
    assert 'reopened 1 failed events' in capsys.readouterr().out
    with SessionLocal() as db:
        job = db.scalar(select(ProcessingJob))
        assert (job.status, job.attempts, job.finished_at) == ('pending', 0, None)
        assert db.scalar(select(EventInbox.status)) == 'pending'
    assert drain_jobs() == 1
    with SessionLocal() as db:
        assert _answer(db).status == 'completed'
        assert db.scalar(select(EventInbox.status)) == 'processed'
    assert cli.main(['retry-failed-events']) == 0
    assert 'reopened 0 failed events' in capsys.readouterr().out


def test_retried_event_of_an_erased_answer_stays_suppressed(writer_token, monkeypatch):
    _send(writer_token, load_fixture('answer_completed'))
    with SessionLocal() as db:
        _fail_all_attempts(db, monkeypatch, settings.job_max_attempts)
    _send(writer_token, load_fixture('erasure_requested'))
    drain_jobs()
    assert cli.main(['retry-failed-events']) == 0
    assert drain_jobs() == 1
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Answer)) == 0
        assert set(db.scalars(select(EventInbox.status))) == {'processed', 'suppressed'}


def test_maintenance_removes_only_finished_jobs(writer_token):
    for name in ('answer_completed', 'answer_failed', 'answer_cancelled'):
        _send(writer_token, load_fixture(name))
    with SessionLocal() as db:
        for job, status in zip(db.scalars(select(ProcessingJob)), ('done', 'failed', 'pending'), strict=True):
            job.status = status
        db.commit()
        run_maintenance(db)
        assert sorted(db.scalars(select(ProcessingJob.status))) == ['failed', 'pending']
        assert db.scalar(select(func.count()).select_from(EventInbox)) == 3


@pytest.mark.parametrize('name', ['answer', 'feedback'])
def test_undecryptable_content_does_not_lose_the_event(writer_token, monkeypatch, caplog, name):
    _send(writer_token, _full_completed() if name == 'answer' else load_fixture('answer_completed'))
    if name == 'feedback':
        drain_jobs()
        _send(writer_token, load_fixture('feedback_full_content'))
    monkeypatch.setattr(settings, 'secret_key', secrets.token_hex(32))
    with caplog.at_level(logging.ERROR, logger='app.services.projection'):
        assert drain_jobs() == 1
    assert 'cannot be decrypted' in caplog.text
    with SessionLocal() as db:
        answer = _answer(db)
        assert (answer.status, answer.feedback_rating) == ('completed', None if name == 'answer' else 'helpful')
        assert db.scalar(select(func.count()).select_from(AnswerContent)) == 0
        assert set(db.scalars(select(EventInbox.status))) == {'processed'}


def test_failed_job_content_is_dropped_after_retention(writer_token, monkeypatch):
    _send(writer_token, _full_completed())

    def broken(*args, **kwargs):
        raise RuntimeError('boom')

    monkeypatch.setattr('app.worker.project_inbox_event', broken)
    monkeypatch.setattr(settings, 'job_max_attempts', 1)
    with SessionLocal() as db:
        assert process_next_job(db) is True
        run_maintenance(db)
        inbox = db.scalar(select(EventInbox))
        db.refresh(inbox)
        assert inbox.status == 'failed' and inbox.content_encrypted is not None

        assert purge_expired_inbox_content(db) == 0
        later = datetime.now(timezone.utc) + timedelta(days=settings.content_retention_days, minutes=1)
        assert purge_expired_inbox_content(db, later) == 1
        db.commit()
        db.refresh(inbox)
        assert inbox.content_encrypted is None
        assert inbox.payload is not None


def test_maintenance_drops_expired_inbox_content(writer_token):
    _send(writer_token, _full_completed())
    with SessionLocal() as db:
        inbox = db.scalar(select(EventInbox))
        inbox.received_at = datetime.now(timezone.utc) - timedelta(days=settings.content_retention_days, minutes=1)
        db.commit()
        run_maintenance(db)
        db.refresh(inbox)
        assert inbox.content_encrypted is None


def test_benchmark_purpose_is_kept(writer_token):
    _send(writer_token, load_fixture('benchmark_answer'))
    drain_jobs()
    with SessionLocal() as db:
        answer = _answer(db)
        assert (answer.purpose, answer.run_id, answer.query_id) == ('benchmark', 'run-1', 'service-017')
        assert answer.is_benchmark is True


def test_parked_feedback_keeps_its_purpose_and_attaches_to_the_benchmark_answer(writer_token):
    answer = load_fixture('benchmark_answer')
    feedback = load_fixture('feedback_upserted')
    feedback.update(answer_id=answer['answer_id'], purpose='benchmark', run_id='run-1', query_id='service-017')
    _send(writer_token, feedback)
    drain_jobs()
    with SessionLocal() as db:
        row = db.scalar(select(FeedbackHistory))
        assert (row.state, row.purpose) == ('pending', 'benchmark')

    _send(writer_token, answer)
    drain_jobs()
    with SessionLocal() as db:
        row = db.scalar(select(FeedbackHistory))
        assert (row.state, row.purpose) == ('attached', 'benchmark')
        assert _answer(db).feedback_rating == 'helpful'


def test_production_feedback_is_stored_with_production_purpose(writer_token):
    _send(writer_token, load_fixture('feedback_upserted'))
    drain_jobs()
    with SessionLocal() as db:
        assert db.scalar(select(FeedbackHistory)).purpose == 'production'


def test_lock_answer_is_noop_on_sqlite():
    with SessionLocal() as db:
        projection.lock_answer(db, 'demo', 'weave-eu-01', uuid.uuid4())


def test_inbox_keeps_no_payload_json_with_content(writer_token):
    _send(writer_token, _full_completed())
    with SessionLocal() as db:
        assert 'Kundenkonto' not in json.dumps(db.scalar(select(EventInbox)).payload)
