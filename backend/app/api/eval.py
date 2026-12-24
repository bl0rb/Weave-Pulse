import uuid
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer, selectinload

from app.api.events import error_response
from app.api.golden_sets import MAX_VERSION, Name, StorableText, find_golden_set, golden_set_not_found
from app.core.auth import Principal, require_scope
from app.core.db import get_db
from app.models.models import EvalRun, GoldenSet
from app.services.access import visible_run_clauses
from app.services.eval_compare import DEFAULT_MIN_COVERAGE
from app.services.eval_pagination import InvalidCursor, decode_cursor, encode_cursor
from app.services.eval_runner import (
    CANCELLED,
    COMPLETED,
    QUEUED,
    RUNNING,
    build_comparison,
    run_results,
    target_available,
)

router = APIRouter()

RunStatus = Literal['queued', 'running', 'completed', 'failed', 'cancelled']
OpaqueId = Annotated[StorableText, StringConstraints(min_length=1, max_length=200)]


class EvalRunCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    installation_id: OpaqueId
    bot_id: OpaqueId
    golden_set: Name
    version: int = Field(ge=1, le=MAX_VERSION)
    baseline_id: uuid.UUID | None = None
    min_coverage: float = Field(default=DEFAULT_MIN_COVERAGE, ge=0.0, le=1.0)


def _timestamp(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()


def run_summary(run: EvalRun) -> dict:
    return {
        'run_id': str(run.id),
        'installation_id': run.installation_id,
        'bot_id': run.bot_id,
        'golden_set': run.golden_set.name,
        'version': run.golden_set.version,
        'baseline_id': str(run.baseline_id) if run.baseline_id else None,
        'status': run.status,
        'result': run.result,
        'cancel_requested': run.cancel_requested_at is not None,
        'error': run.error,
        'created_at': _timestamp(run.created_at),
        'started_at': _timestamp(run.started_at),
        'finished_at': _timestamp(run.finished_at),
    }


def result_view(result) -> dict:
    return {
        'query_id': result.query_id,
        'case_hash': result.case_hash,
        'status': result.status,
        'answer_id': str(result.answer_id) if result.answer_id else None,
        'outcome': result.outcome,
        'outcome_matched': result.outcome_matched,
        'comparable': result.comparable,
        'metrics': result.metrics,
        'versions': result.versions,
        'required_facts_status': result.required_facts_status,
        'search_hits': result.search_hits,
        'chat_sources': result.chat_sources,
        'search_latency_ms': result.search_latency_ms,
        'chat_latency_ms': result.chat_latency_ms,
        'error': result.error,
    }


def run_view(db: Session, run: EvalRun) -> dict:
    results = run_results(db, run.id)
    measured = {result.case_id for result in results}
    return {
        **run_summary(run),
        'config': run.config,
        'versions': run.versions,
        'metrics': run.metrics,
        'progress': {'cases': len(run.golden_set.cases), 'measured': len(measured)},
        'comparison': run.comparison,
        'results': [result_view(result) for result in results],
    }


def find_run(db: Session, principal: Principal, run_id: uuid.UUID) -> EvalRun | None:
    return db.scalar(select(EvalRun).where(EvalRun.id == run_id, *visible_run_clauses(principal)))


def find_installation_run(db: Session, principal: Principal, run_id: uuid.UUID) -> EvalRun | None:
    run = db.scalar(select(EvalRun).where(EvalRun.id == run_id, EvalRun.tenant_id == principal.tenant_id))
    if run is None or not principal.can_read_installation(run.installation_id):
        return None
    return run


def baseline_matches(baseline: EvalRun, installation_id: str, golden_set_name: str) -> bool:
    return baseline.installation_id == installation_id and baseline.golden_set.name == golden_set_name


def _invalid_baseline() -> JSONResponse:
    return error_response(
        422, 'invalid_baseline', 'Baseline must be a completed run of the same installation and golden set'
    )


def _run_not_found() -> JSONResponse:
    return error_response(404, 'run_not_found', 'Eval run not found')


@router.post('/v1/eval/runs', status_code=status.HTTP_202_ACCEPTED)
def create_run(
    body: EvalRunCreate,
    principal: Principal = Depends(require_scope('eval:run')),
    db: Session = Depends(get_db),
):
    if not principal.can_read_installation(body.installation_id):
        return error_response(403, 'installation_forbidden', 'Credential is not valid for this installation')
    if not target_available(principal, body.installation_id):
        return error_response(422, 'unknown_target', 'No Weave target is configured for this installation')
    golden_set = find_golden_set(db, principal.tenant_id, body.golden_set, body.version)
    if golden_set is None:
        return golden_set_not_found()
    if body.baseline_id is not None:
        baseline = find_run(db, principal, body.baseline_id)
        if (
            baseline is None
            or baseline.status != COMPLETED
            or not baseline_matches(baseline, body.installation_id, golden_set.name)
        ):
            return _invalid_baseline()
    run = EvalRun(
        tenant_id=principal.tenant_id,
        installation_id=body.installation_id,
        bot_id=body.bot_id,
        golden_set_id=golden_set.id,
        baseline_id=body.baseline_id,
        status=QUEUED,
        config={
            'golden_set': golden_set.name,
            'version': golden_set.version,
            'golden_set_hash': golden_set.content_hash,
            'k_values': golden_set.k_values,
            'min_coverage': body.min_coverage,
        },
        created_by_token_id=principal.token_id,
    )
    db.add(run)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if find_golden_set(db, principal.tenant_id, body.golden_set, body.version) is None:
            return golden_set_not_found()
        if body.baseline_id is not None and find_run(db, principal, body.baseline_id) is None:
            return _invalid_baseline()
        raise
    return JSONResponse(
        {'run_id': str(run.id), 'status': run.status},
        status_code=status.HTTP_202_ACCEPTED,
        headers={'Location': f'/v1/eval/runs/{run.id}'},
    )


@router.get('/v1/eval/runs')
def list_runs(
    installation_id: OpaqueId | None = None,
    status_filter: RunStatus | None = Query(default=None, alias='status'),
    golden_set: Name | None = None,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(require_scope('eval:run')),
    db: Session = Depends(get_db),
):
    query = select(EvalRun).where(*visible_run_clauses(principal))
    if installation_id is not None:
        query = query.where(EvalRun.installation_id == installation_id)
    if status_filter is not None:
        query = query.where(EvalRun.status == status_filter)
    if golden_set is not None:
        query = query.join(GoldenSet, GoldenSet.id == EvalRun.golden_set_id).where(GoldenSet.name == golden_set)
    if cursor:
        try:
            created_at_raw, run_id_raw = decode_cursor(cursor, 2)
            created_at = datetime.fromisoformat(created_at_raw)
            after_id = uuid.UUID(run_id_raw)
        except (InvalidCursor, AttributeError, TypeError, ValueError):
            return error_response(400, 'invalid_cursor', 'Invalid cursor')
        query = query.where(
            or_(EvalRun.created_at < created_at, and_(EvalRun.created_at == created_at, EvalRun.id < after_id))
        )
    query = query.options(
        selectinload(EvalRun.golden_set),
        defer(EvalRun.comparison),
        defer(EvalRun.metrics),
        defer(EvalRun.versions),
        defer(EvalRun.config),
        defer(EvalRun.case_attempts),
    )
    rows = db.scalars(query.order_by(EvalRun.created_at.desc(), EvalRun.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        next_cursor = encode_cursor([page[-1].created_at.isoformat(), str(page[-1].id)])
    return {'items': [run_summary(run) for run in page], 'next_cursor': next_cursor}


@router.get('/v1/eval/runs/{run_id}')
def get_run(
    run_id: uuid.UUID,
    principal: Principal = Depends(require_scope('eval:run')),
    db: Session = Depends(get_db),
):
    run = find_run(db, principal, run_id)
    if run is None:
        return _run_not_found()
    return run_view(db, run)


@router.post('/v1/eval/runs/{run_id}/cancel', status_code=status.HTTP_202_ACCEPTED)
def cancel_run(
    run_id: uuid.UUID,
    principal: Principal = Depends(require_scope('eval:run')),
    db: Session = Depends(get_db),
):
    run = find_installation_run(db, principal, run_id)
    if run is None:
        return _run_not_found()
    now = datetime.now(timezone.utc)
    cancelled = db.execute(
        update(EvalRun)
        .where(EvalRun.id == run_id, EvalRun.status == QUEUED)
        .values(status=CANCELLED, cancel_requested_at=now, finished_at=now)
    ).rowcount
    if not cancelled:
        db.execute(
            update(EvalRun)
            .where(EvalRun.id == run_id, EvalRun.status == RUNNING, EvalRun.cancel_requested_at.is_(None))
            .values(cancel_requested_at=now)
        )
    db.commit()
    db.refresh(run)
    if run.status not in (QUEUED, RUNNING, CANCELLED):
        return error_response(409, 'run_finished', f'Eval run is already {run.status}')
    return JSONResponse(
        {'run_id': str(run.id), 'status': run.status, 'cancel_requested': True},
        status_code=status.HTTP_202_ACCEPTED,
    )


@router.get('/v1/eval/runs/{run_id}/compare')
def compare_run(
    run_id: uuid.UUID,
    baseline_id: uuid.UUID | None = None,
    principal: Principal = Depends(require_scope('eval:run')),
    db: Session = Depends(get_db),
):
    run = find_run(db, principal, run_id)
    if run is None:
        return _run_not_found()
    baseline_id = baseline_id or run.baseline_id
    if baseline_id is None:
        return error_response(422, 'missing_baseline', 'baseline_id is required')
    baseline = find_run(db, principal, baseline_id)
    if baseline is None:
        return error_response(404, 'baseline_not_found', 'Baseline run not found')
    if baseline.id == run.id or not baseline_matches(baseline, run.installation_id, run.golden_set.name):
        return error_response(
            422, 'invalid_baseline', 'Baseline must be another run of the same installation and golden set'
        )
    if run.status != COMPLETED or baseline.status != COMPLETED:
        return error_response(409, 'run_not_completed', 'Both runs must be completed')
    return build_comparison(db, baseline, run)
