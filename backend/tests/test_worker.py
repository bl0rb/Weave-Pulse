import threading
import time

import pytest
from sqlalchemy import select

from app import worker
from app.core.config import DEFAULT_SECRET_KEY, settings
from app.core.db import SessionLocal
from app.models.models import Answer
from tests.conftest import client, load_fixture, post_event


def test_blocked_eval_step_does_not_delay_event_processing(monkeypatch, writer_token):
    eval_started = threading.Event()
    release_eval = threading.Event()

    def blocking_eval_step(db):
        eval_started.set()
        release_eval.wait(10)
        return False

    monkeypatch.setattr(worker, 'process_next_eval_step', blocking_eval_step)
    monkeypatch.setattr(settings, 'worker_poll_interval_seconds', 0.05)
    stop = threading.Event()
    runner = threading.Thread(target=worker.run_forever, args=(stop,), daemon=True)
    runner.start()
    try:
        assert eval_started.wait(5)
        assert post_event(client, writer_token, load_fixture('answer_completed')).status_code == 202
        deadline = time.monotonic() + 5
        projected = False
        while time.monotonic() < deadline and not projected:
            with SessionLocal() as db:
                projected = db.scalar(select(Answer)) is not None
            time.sleep(0.05)
        assert projected
    finally:
        stop.set()
        release_eval.set()
        runner.join(5)
    assert not runner.is_alive()


def test_role_events_runs_no_eval_step(monkeypatch):
    calls = []
    monkeypatch.setattr(worker, 'process_next_eval_step', lambda db: calls.append(db) or False)
    assert worker.main(['--once', '--role', 'events']) == 0
    assert calls == []
    assert worker.main(['--once', '--role', 'eval']) == 0
    assert len(calls) == 1


@pytest.mark.parametrize('role', ['events', 'eval', 'all'])
def test_worker_refuses_an_insecure_secret_key(monkeypatch, role):
    monkeypatch.setattr(settings, 'secret_key', DEFAULT_SECRET_KEY)
    with pytest.raises(RuntimeError, match='PULSE_SECRET_KEY'):
        worker.main(['--once', '--role', role])
