import hashlib
import logging
import os
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError, InterfaceError, OperationalError
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.config import settings
from app.models.models import EvalResult, EvalRun, EvalRunCollection, EvalTarget, GoldenSet, GoldenSetCase
from app.services.eval_compare import DEFAULT_MIN_COVERAGE, compare_runs, unmeasured
from app.services.eval_metrics import rank_metrics, summarize_results, summarize_versions
from app.services.projection import NONE_COLLECTION, mark_benchmark_answers
from app.services.weave_client import (
    BENCHMARK_PURPOSE,
    DEFAULT_TIMEOUT_SECONDS,
    SEARCH_CANDIDATES,
    VECTOR_STORE_FAILURE,
    WeaveAuthFailed,
    WeaveBenchmarkUnsupported,
    WeaveClient,
    WeaveIndeterminate,
    WeaveInvalidResponse,
    WeaveRejected,
    WeaveRetryable,
    WeaveUnavailable,
)

logger = logging.getLogger(__name__)

QUEUED = 'queued'
RUNNING = 'running'
COMPLETED = 'completed'
FAILED = 'failed'
CANCELLED = 'cancelled'
ACTIVE_STATUSES = (QUEUED, RUNNING)
FINISHED_STATUSES = (COMPLETED, FAILED, CANCELLED)

RESULT_COMPLETED = 'completed'
RESULT_ERROR = 'error'

DEFAULT_MIN_INTERVAL_SECONDS = 0.5
DEFAULT_RETRY_DELAY_SECONDS = 5.0
MAX_RETRY_DELAY_SECONDS = 300.0
MAX_CASE_RETRIES = 5
MAX_CONSECUTIVE_UNAVAILABLE_CASES = 3
NOTHING_MEASURED = 'nothing_measured'
EVAL_LOCK_CLASS = 0x45564C

transport: httpx.BaseTransport | None = None
clock = time.time
sleep = time.sleep


@dataclass
class TargetState:
    last_request_at: float | None = None
    blocked_until: float = 0.0


@dataclass(frozen=True)
class Target:
    installation_id: str
    base_url: str
    token: str
    min_interval_seconds: float
    timeout_seconds: float
    allow_unmarked: bool = False


class TargetConfigError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _moment(seconds: float | None) -> datetime | None:
    return None if seconds is None else datetime.fromtimestamp(seconds, timezone.utc)


def _seconds(moment: datetime | None) -> float | None:
    if moment is None:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp()


def load_target_state(db: Session, installation_id: str) -> TargetState:
    row = db.get(EvalTarget, installation_id)
    if row is None:
        return TargetState()
    return TargetState(
        last_request_at=_seconds(row.last_request_at), blocked_until=_seconds(row.blocked_until) or 0.0
    )


def save_target_state(db: Session, installation_id: str, state: TargetState) -> None:
    row = db.get(EvalTarget, installation_id)
    if row is None:
        row = EvalTarget(installation_id=installation_id)
        db.add(row)
    row.last_request_at = _moment(state.last_request_at)
    row.blocked_until = _moment(state.blocked_until) if state.blocked_until else None


def target_belongs_to_tenant(tenant_id: str, installation_id: str) -> bool:
    target = settings.weave_targets.get(installation_id)
    return target is not None and target.get('tenant_id') == tenant_id


def target_available(principal: Principal, installation_id: str) -> bool:
    return principal.can_read_installation(installation_id) and target_belongs_to_tenant(
        principal.tenant_id, installation_id
    )


def _target_text(config: dict, key: str) -> str:
    value = config.get(key, '')
    if not isinstance(value, str):
        raise TargetConfigError('target_invalid')
    return value


def _target_number(config: dict, key: str, default: float) -> float:
    value = config.get(key, str(default))
    if not isinstance(value, str):
        raise TargetConfigError('target_invalid')
    try:
        return float(value)
    except ValueError as exc:
        raise TargetConfigError('target_invalid') from exc


def _target_flag(config: dict, key: str) -> bool:
    value = config.get(key, False)
    if isinstance(value, str):
        value = {'true': True, 'false': False}.get(value.strip().lower())
    if not isinstance(value, bool):
        raise TargetConfigError('target_invalid')
    return value


def resolve_target(tenant_id: str, installation_id: str) -> Target:
    config = settings.weave_targets.get(installation_id)
    if not config or not target_belongs_to_tenant(tenant_id, installation_id):
        raise TargetConfigError('target_not_configured')
    base_url = _target_text(config, 'base_url')
    if not base_url.startswith(('https://', 'http://')):
        raise TargetConfigError('target_invalid')
    token_env = _target_text(config, 'token_env')
    token = os.environ.get(token_env, '').strip() if token_env else ''
    if not token:
        raise TargetConfigError('target_token_missing')
    min_interval = _target_number(config, 'min_interval_ms', DEFAULT_MIN_INTERVAL_SECONDS * 1000) / 1000
    timeout = _target_number(config, 'timeout_seconds', DEFAULT_TIMEOUT_SECONDS)
    if min_interval < 0 or timeout <= 0:
        raise TargetConfigError('target_invalid')
    allow_unmarked = _target_flag(config, 'allow_unmarked')
    return Target(installation_id, base_url, token, min_interval, timeout, allow_unmarked)


def _pace(state: TargetState, interval: float) -> None:
    if state.last_request_at is not None:
        wait = state.last_request_at + interval - clock()
        if wait > 0:
            sleep(wait)
    state.last_request_at = clock()


@contextmanager
def target_lock(db: Session, installation_id: str) -> Iterator[bool]:
    bind = db.get_bind()
    if bind.dialect.name != 'postgresql':
        yield True
        return
    key = int.from_bytes(hashlib.sha256(installation_id.encode('utf-8')).digest()[:4], 'big', signed=True)
    params = {'lock_class': EVAL_LOCK_CLASS, 'key': key}
    with bind.connect() as connection:
        connection.execution_options(isolation_level='AUTOCOMMIT')
        acquired = bool(connection.scalar(text('SELECT pg_try_advisory_lock(:lock_class, :key)'), params))
        try:
            yield acquired
        finally:
            if acquired:
                connection.execute(text('SELECT pg_advisory_unlock(:lock_class, :key)'), params)


def _finish(run: EvalRun, status: str, now: datetime, error: str | None = None) -> None:
    run.status = status
    run.finished_at = now
    if error is not None:
        run.error = error
    run.case_attempts = {}


def result_collections(result: EvalResult) -> set[str]:
    hits = [*(result.search_hits or []), *(result.chat_sources or [])]
    return {hit.get('collection') or NONE_COLLECTION for hit in hits if isinstance(hit, dict)}


def run_collections(db: Session, run_id: uuid.UUID) -> set[str]:
    return set(db.scalars(select(EvalRunCollection.collection).where(EvalRunCollection.run_id == run_id)))


def add_run_collections(db: Session, run_id: uuid.UUID, collections: set[str]) -> None:
    for collection in sorted(collections - run_collections(db, run_id)):
        db.add(EvalRunCollection(run_id=run_id, collection=collection))


def run_results(db: Session, run_id: uuid.UUID) -> list[EvalResult]:
    return list(db.scalars(select(EvalResult).where(EvalResult.run_id == run_id).order_by(EvalResult.id)))


def build_comparison(db: Session, baseline: EvalRun, candidate: EvalRun) -> dict:
    golden_set = candidate.golden_set
    return compare_runs(
        baseline_run=baseline,
        candidate_run=candidate,
        baseline_results=run_results(db, baseline.id),
        candidate_results=run_results(db, candidate.id),
        candidate_cases=golden_set.cases,
        k_values=golden_set.k_values,
        min_coverage=(candidate.config or {}).get('min_coverage', DEFAULT_MIN_COVERAGE),
    )


def _finalize(db: Session, run: EvalRun, golden_set: GoldenSet, now: datetime) -> None:
    results = run_results(db, run.id)
    run.metrics = summarize_results(results, {case.id: case for case in golden_set.cases}, golden_set.k_values)
    run.versions = summarize_versions(results)
    if all(unmeasured(result) for result in results):
        unreachable = all(result.error == WeaveUnavailable.code for result in results)
        _finish(run, FAILED, now, WeaveUnavailable.code if unreachable else NOTHING_MEASURED)
        return
    if run.baseline_id is not None:
        baseline = db.get(EvalRun, run.baseline_id)
        if baseline is not None and baseline.status == COMPLETED:
            run.comparison = build_comparison(db, baseline, run)
            run.result = run.comparison['result']
            add_run_collections(db, run.id, run_collections(db, baseline.id))
        else:
            run.result = 'inconclusive'
    answer_ids = [result.answer_id for result in results if result.answer_id is not None]
    mark_benchmark_answers(db, run.tenant_id, run.installation_id, answer_ids)
    _finish(run, COMPLETED, now)


def _measure(
    run: EvalRun, golden_set: GoldenSet, case: GoldenSetCase, target: Target, state: TargetState
) -> EvalResult:
    k_values = golden_set.k_values
    final_k = min(max(k_values), SEARCH_CANDIDATES)
    metrics: dict = {}
    versions: dict = {'bot_id': run.bot_id}
    errors: list[str] = []
    vector_store_failure: str | None = None
    result = EvalResult(
        run_id=run.id,
        case_id=case.id,
        query_id=case.query_id,
        case_hash=case.case_hash,
        search_hits=[],
        chat_sources=[],
    )
    with WeaveClient(
        target.base_url, target.token, timeout_seconds=target.timeout_seconds, transport=transport
    ) as client:
        _pace(state, target.min_interval_seconds)
        try:
            search = client.search(case.question, final_k=final_k, run_id=run.id, query_id=case.query_id)
        except (WeaveRejected, WeaveInvalidResponse) as exc:
            search_purpose = exc.purpose
            errors.append(_error_code('search', exc))
        else:
            search_purpose = search.purpose
            versions.update(search.versions)
            if search.failure:
                errors.append(f'search:{search.failure}')
                if search.failure == VECTOR_STORE_FAILURE:
                    vector_store_failure = search.failure
            else:
                result.search_hits = search.hits
                result.search_latency_ms = search.latency_ms
                metrics['search'] = rank_metrics(
                    search.hits, case.expected_lineage_ids, k_values, limit=final_k
                )
        marked = search_purpose == BENCHMARK_PURPOSE
        if not marked and not target.allow_unmarked:
            raise WeaveBenchmarkUnsupported()
        _pace(state, target.min_interval_seconds)
        try:
            chat = client.chat(
                case.question, bot_id=run.bot_id, run_id=run.id, query_id=case.query_id, retry_safe=marked
            )
        except (WeaveRejected, WeaveInvalidResponse, WeaveIndeterminate) as exc:
            errors.append(_error_code('chat', exc))
        else:
            result.answer_id = chat.answer_id
            versions.update(chat.versions)
            chat_failure = chat.failure or vector_store_failure
            if chat_failure:
                errors.append(f'chat:{chat_failure}')
            else:
                result.outcome = chat.outcome
                if case.expected_outcome and chat.outcome is not None:
                    result.outcome_matched = chat.outcome == case.expected_outcome
                result.chat_sources = chat.context or []
                result.chat_latency_ms = chat.latency_ms
                if chat.context is not None:
                    metrics['chat'] = rank_metrics(chat.context, case.expected_lineage_ids, k_values)
    result.metrics = metrics
    result.versions = versions
    result.comparable = bool(metrics) and all(entry['comparable'] for entry in metrics.values())
    result.status = RESULT_ERROR if errors else RESULT_COMPLETED
    result.error = ','.join(errors) or None
    return result


def _error_code(call: str, exc: Exception) -> str:
    if isinstance(exc, WeaveRejected):
        return f'{call}:{exc.code}:{exc.status_code}'
    return f'{call}:{getattr(exc, "code", "weave_error")}'


def _set_case_attempts(run: EvalRun, case_id: uuid.UUID, attempts: int | None) -> None:
    case_attempts = dict(run.case_attempts or {})
    if attempts is None:
        case_attempts.pop(str(case_id), None)
    else:
        case_attempts[str(case_id)] = attempts
    run.case_attempts = case_attempts


def _defer(run: EvalRun, case_id: uuid.UUID, state: TargetState, exc: WeaveRetryable) -> bool:
    attempts = int((run.case_attempts or {}).get(str(case_id), 0)) + 1
    if attempts > MAX_CASE_RETRIES:
        return False
    _set_case_attempts(run, case_id, attempts)
    delay = exc.retry_after
    if delay is None:
        delay = DEFAULT_RETRY_DELAY_SECONDS * 2 ** (attempts - 1)
    state.blocked_until = clock() + min(max(delay, 0.0), MAX_RETRY_DELAY_SECONDS)
    return True


def _failed_result(run: EvalRun, case: GoldenSetCase, exc: WeaveRetryable) -> EvalResult:
    return EvalResult(
        run_id=run.id,
        case_id=case.id,
        query_id=case.query_id,
        case_hash=case.case_hash,
        status=RESULT_ERROR,
        comparable=False,
        search_hits=[],
        chat_sources=[],
        metrics={},
        versions={'bot_id': run.bot_id},
        error=exc.code,
    )


def _target_unreachable(db: Session, run_id: uuid.UUID) -> bool:
    latest = list(db.scalars(
        select(EvalResult.error)
        .where(EvalResult.run_id == run_id)
        .order_by(EvalResult.id.desc())
        .limit(MAX_CONSECUTIVE_UNAVAILABLE_CASES)
    ))
    return latest == [WeaveUnavailable.code] * MAX_CONSECUTIVE_UNAVAILABLE_CASES


def _store_result(db: Session, run: EvalRun, result: EvalResult) -> None:
    run_id, case_id = run.id, result.case_id
    try:
        _set_case_attempts(run, case_id, None)
        db.add(result)
        db.flush()
        add_run_collections(db, run_id, result_collections(result))
        if result.answer_id is not None:
            mark_benchmark_answers(db, run.tenant_id, run.installation_id, [result.answer_id])
        if _target_unreachable(db, run_id):
            _finish(run, FAILED, utcnow(), WeaveUnavailable.code)
        db.commit()
    except IntegrityError:
        db.rollback()
        stored = select(EvalResult.id).where(EvalResult.run_id == run_id, EvalResult.case_id == case_id)
        if db.scalar(stored) is None:
            raise


def _step(db: Session, run_id: uuid.UUID, state: TargetState) -> bool:
    db.expire_all()
    run = db.get(EvalRun, run_id)
    if run is None or run.status not in ACTIVE_STATUSES:
        db.rollback()
        return False
    now = utcnow()
    if run.cancel_requested_at is not None:
        _finish(run, CANCELLED, now)
        db.commit()
        return True
    try:
        target = resolve_target(run.tenant_id, run.installation_id)
    except TargetConfigError as exc:
        _finish(run, FAILED, now, exc.code)
        db.commit()
        return True
    if clock() < state.blocked_until:
        db.rollback()
        return False
    if run.status == QUEUED:
        claimed = db.execute(
            update(EvalRun)
            .where(EvalRun.id == run.id, EvalRun.status == QUEUED)
            .values(status=RUNNING, started_at=now, attempts=EvalRun.attempts + 1)
            .execution_options(synchronize_session=False)
        ).rowcount
        if not claimed:
            db.rollback()
            return False
        db.refresh(run)
    golden_set = run.golden_set
    done = set(db.scalars(select(EvalResult.case_id).where(EvalResult.run_id == run.id)))
    case = next((case for case in golden_set.cases if case.id not in done), None)
    if case is None:
        _finalize(db, run, golden_set, now)
        db.commit()
        return True
    db.commit()

    try:
        result = _measure(run, golden_set, case, target, state)
    except WeaveRetryable as exc:
        if _defer(run, case.id, state, exc):
            db.commit()
            return True
        result = _failed_result(run, case, exc)
    except (WeaveAuthFailed, WeaveBenchmarkUnsupported) as exc:
        run = db.get(EvalRun, run_id)
        _finish(run, FAILED, utcnow(), exc.code)
        db.commit()
        return True
    _store_result(db, run, result)
    return True


def _fail_after_error(db: Session, run_id: uuid.UUID) -> None:
    db.rollback()
    run = db.get(EvalRun, run_id)
    if run is not None and run.status in ACTIVE_STATUSES:
        _finish(run, FAILED, utcnow(), 'internal_error')
        db.commit()


def _step_installation(db: Session, installation_id: str) -> bool:
    run_ids = list(db.scalars(
        select(EvalRun.id)
        .where(EvalRun.installation_id == installation_id, EvalRun.status.in_(ACTIVE_STATUSES))
        .order_by(EvalRun.created_at, EvalRun.id)
    ))
    state = load_target_state(db, installation_id)
    db.rollback()
    for run_id in run_ids:
        try:
            worked = _step(db, run_id, state)
        except (OperationalError, InterfaceError):
            db.rollback()
            raise
        except Exception:
            logger.exception('eval run %s failed', run_id)
            _fail_after_error(db, run_id)
            worked = True
        if worked:
            save_target_state(db, installation_id, state)
            db.commit()
            return True
    return False


def process_next_eval_step(db: Session) -> bool:
    blocked = select(EvalTarget.installation_id).where(EvalTarget.blocked_until > _moment(clock()))
    installation_ids = list(db.scalars(
        select(EvalRun.installation_id)
        .outerjoin(EvalTarget, EvalTarget.installation_id == EvalRun.installation_id)
        .where(EvalRun.status.in_(ACTIVE_STATUSES), EvalRun.installation_id.not_in(blocked))
        .group_by(EvalRun.installation_id, EvalTarget.last_request_at)
        .order_by(
            EvalTarget.last_request_at.asc().nulls_first(), func.min(EvalRun.created_at), EvalRun.installation_id
        )
    ))
    db.rollback()
    for installation_id in installation_ids:
        with target_lock(db, installation_id) as acquired:
            if acquired and _step_installation(db, installation_id):
                return True
    return False
