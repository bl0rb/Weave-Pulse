import argparse
import logging
import signal
import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import SessionLocal
from app.models.models import EventInbox, ProcessingJob
from app.services.eval_runner import process_next_eval_step
from app.services.projection import (
    orphan_pending_feedback,
    project_inbox_event,
    purge_expired_content,
    purge_expired_inbox_content,
)

logger = logging.getLogger(__name__)

JOB_PENDING = 'pending'
JOB_DONE = 'done'
JOB_FAILED = 'failed'


def _retry_delay(attempts: int) -> timedelta:
    seconds = min(settings.job_retry_base_seconds * 2 ** max(attempts - 1, 0), settings.job_retry_max_seconds)
    return timedelta(seconds=seconds)


def _record_failure(db: Session, job_id: int, exc: Exception) -> None:
    now = datetime.now(timezone.utc)
    job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id).with_for_update())
    if job is None:
        db.rollback()
        return
    job.attempts += 1
    job.last_error = type(exc).__name__
    if job.attempts >= settings.job_max_attempts:
        job.status = JOB_FAILED
        job.finished_at = now
        db.execute(update(EventInbox).where(EventInbox.id == job.inbox_id).values(status='failed'))
    else:
        job.available_at = now + _retry_delay(job.attempts)
    db.commit()


def process_next_job(db: Session) -> bool:
    now = datetime.now(timezone.utc)
    job = db.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.status == JOB_PENDING, ProcessingJob.available_at <= now)
        .order_by(ProcessingJob.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        db.rollback()
        return False
    job_id = job.id
    try:
        inbox = db.get(EventInbox, job.inbox_id)
        project_inbox_event(db, inbox, now)
        job.attempts += 1
        job.status = JOB_DONE
        job.finished_at = now
        job.last_error = None
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception('processing job %s failed', job_id)
        _record_failure(db, job_id, exc)
    return True


def run_maintenance(db: Session) -> None:
    orphaned = orphan_pending_feedback(db)
    purged = purge_expired_content(db)
    purged_inbox = purge_expired_inbox_content(db)
    db.commit()
    if orphaned or purged or purged_inbox:
        logger.info(
            'maintenance: orphaned_feedback=%s purged_content=%s purged_inbox_content=%s',
            orphaned,
            purged,
            purged_inbox,
        )


def run_events_once(limit: int | None = None) -> int:
    limit = limit or settings.worker_batch_size
    processed = 0
    with SessionLocal() as db:
        while processed < limit and process_next_job(db):
            processed += 1
        run_maintenance(db)
    return processed


def run_eval_once() -> int:
    with SessionLocal() as db:
        return int(process_next_eval_step(db))


def run_once(limit: int | None = None) -> int:
    return run_events_once(limit) + run_eval_once()


def _loop(stop: threading.Event, step, name: str) -> None:
    while not stop.is_set():
        try:
            processed = step()
        except Exception:
            logger.exception('%s iteration failed', name)
            processed = 0
        if processed == 0:
            stop.wait(settings.worker_poll_interval_seconds)


ROLES = {'events': (('events', run_events_once),), 'eval': (('eval', run_eval_once),)}
ROLES['all'] = ROLES['events'] + ROLES['eval']


def run_forever(stop: threading.Event, role: str = 'all') -> None:
    threads = [
        threading.Thread(target=_loop, args=(stop, step, name), name=f'pulse-worker-{name}', daemon=True)
        for name, step in ROLES[role]
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m app.worker')
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--role', choices=sorted(ROLES), default='all')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s %(message)s')
    if args.once:
        once = {'events': run_events_once, 'eval': run_eval_once, 'all': run_once}[args.role]
        logger.info('processed %s jobs', once())
        return 0
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    run_forever(stop, args.role)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
