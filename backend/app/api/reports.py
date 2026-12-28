import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, load_only

from app.api.eval import find_run, run_not_found
from app.api.events import error_response
from app.core.auth import Principal, hash_token, require_scope
from app.core.db import get_db
from app.models.models import EvalReport, EvalResult, EvalRun
from app.services.access import utc_iso, visible_run_clauses
from app.services.eval_runner import COMPLETED

router = APIRouter()

REPORT_TOKEN_PREFIX = 'report_'
DEFAULT_REPORT_DAYS = 30
MAX_REPORT_DAYS = 90
MAX_ACTIVE_REPORTS = 20
SCORE_KEY = re.compile(r'recall@\d+|hit@1|mrr')
PUBLIC_VERSIONS = ('bot_version', 'model')
PUBLIC_RESULT_COLUMNS = (
    EvalResult.case_id,
    EvalResult.status,
    EvalResult.outcome,
    EvalResult.outcome_matched,
    EvalResult.metrics,
    EvalResult.chat_latency_ms,
)


class ReportCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    expires_days: int = Field(default=DEFAULT_REPORT_DAYS, ge=1, le=MAX_REPORT_DAYS)


def report_principal(
    principal: Principal = Depends(require_scope('eval:run')),
    _: Principal = Depends(require_scope('quality:admin')),
) -> Principal:
    return principal


def _report_not_found() -> JSONResponse:
    return error_response(404, 'report_not_found', 'Report not found or expired')


def _active():
    return EvalReport.expires_at > datetime.now(timezone.utc)


def _link_view(report: EvalReport) -> dict:
    return {
        'id': str(report.id),
        'created_at': utc_iso(report.created_at),
        'expires_at': utc_iso(report.expires_at),
    }


@router.post('/v1/eval/runs/{run_id}/reports', status_code=status.HTTP_201_CREATED)
def create_report(
    run_id: uuid.UUID,
    body: ReportCreate,
    principal: Principal = Depends(report_principal),
    db: Session = Depends(get_db),
):
    run = find_run(db, principal, run_id)
    if run is None:
        return run_not_found()
    if run.status != COMPLETED:
        return error_response(409, 'run_not_completed', 'Only a completed run can be shared')
    active = db.scalar(select(func.count()).select_from(EvalReport).where(EvalReport.run_id == run_id, _active()))
    if active >= MAX_ACTIVE_REPORTS:
        return error_response(
            409, 'too_many_reports', f'A run can have at most {MAX_ACTIVE_REPORTS} active report links'
        )
    raw_token = REPORT_TOKEN_PREFIX + secrets.token_urlsafe(32)
    report = EvalReport(
        run_id=run_id,
        token_sha256=hash_token(raw_token),
        created_by_token_id=principal.token_id,
        expires_at=datetime.now(timezone.utc) + timedelta(days=body.expires_days),
    )
    db.add(report)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if find_run(db, principal, run_id) is None:
            return run_not_found()
        raise
    return {**_link_view(report), 'token': raw_token}


@router.get('/v1/eval/runs/{run_id}/reports')
def list_reports(
    run_id: uuid.UUID,
    principal: Principal = Depends(report_principal),
    db: Session = Depends(get_db),
):
    if find_run(db, principal, run_id) is None:
        return run_not_found()
    reports = db.scalars(
        select(EvalReport)
        .where(EvalReport.run_id == run_id, _active())
        .order_by(EvalReport.created_at.desc(), EvalReport.id)
    )
    return {'items': [_link_view(report) for report in reports]}


@router.delete('/v1/eval/reports/{report_id}', status_code=status.HTTP_204_NO_CONTENT)
def delete_report(
    report_id: uuid.UUID,
    principal: Principal = Depends(report_principal),
    db: Session = Depends(get_db),
):
    visible_runs = select(EvalRun.id).where(*visible_run_clauses(principal)).scalar_subquery()
    deleted = db.execute(
        delete(EvalReport).where(EvalReport.id == report_id, EvalReport.run_id.in_(visible_runs)),
        execution_options={'synchronize_session': False},
    ).rowcount
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT) if deleted else _report_not_found()


def _scores(metrics: dict | None) -> dict:
    return {
        measurement: {key: value for key, value in values.items() if SCORE_KEY.fullmatch(key)}
        for measurement, values in (metrics or {}).items()
        if isinstance(values, dict) and values.get('comparable')
    }


def report_view(db: Session, report: EvalReport) -> dict:
    run = report.run
    comparison = run.comparison
    compared = {entry['query_id']: entry['status'] for entry in comparison['cases']} if comparison else {}
    results = {
        result.case_id: result
        for result in db.scalars(
            select(EvalResult).where(EvalResult.run_id == run.id).options(load_only(*PUBLIC_RESULT_COLUMNS))
        )
    }
    cases = []
    for case in run.golden_set.cases:
        result = results.get(case.id)
        cases.append({
            'query_id': case.query_id,
            'question': case.question,
            'expected_outcome': case.expected_outcome,
            'status': result.status if result else None,
            'outcome': result.outcome if result else None,
            'outcome_matched': result.outcome_matched if result else None,
            'metrics': _scores(result.metrics if result else None),
            'chat_latency_ms': result.chat_latency_ms if result else None,
            'comparison': compared.get(case.query_id),
        })
    return {
        'golden_set': run.golden_set.name,
        'version': run.golden_set.version,
        'bot_id': run.bot_id,
        'created_at': utc_iso(run.created_at),
        'finished_at': utc_iso(run.finished_at),
        'expires_at': utc_iso(report.expires_at),
        'result': run.result,
        'metrics': run.metrics,
        'versions': {key: run.versions[key] for key in PUBLIC_VERSIONS if key in (run.versions or {})},
        'comparison': {
            key: comparison[key] for key in ('result', 'coverage', 'summary', 'version_changes')
        } if comparison else None,
        'cases': cases,
    }


@router.get('/v1/report')
def read_report(request: Request, response: Response, db: Session = Depends(get_db)):
    response.headers['Cache-Control'] = 'no-store'
    scheme, _, raw_token = request.headers.get('authorization', '').partition(' ')
    raw_token = raw_token.strip()
    if scheme.lower() != 'bearer' or not raw_token.startswith(REPORT_TOKEN_PREFIX):
        return _report_not_found()
    report = db.scalar(
        select(EvalReport)
        .where(EvalReport.token_sha256 == hash_token(raw_token), _active())
        .options(joinedload(EvalReport.run, innerjoin=True).joinedload(EvalRun.golden_set, innerjoin=True))
    )
    if report is None or not report.run.golden_set.cases:
        return _report_not_found()
    return report_view(db, report)
