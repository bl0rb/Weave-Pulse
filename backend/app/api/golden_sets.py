import hashlib
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.events import error_response
from app.core.auth import Principal, require_scope
from app.core.db import get_db
from app.models.models import EvalReport, EvalResult, EvalRun, EvalRunCollection, GoldenSet, GoldenSetCase
from app.services.access import utc_iso
from app.services.eval_compare import INCONCLUSIVE
from app.services.eval_metrics import DEFAULT_K_VALUES
from app.services.eval_pagination import InvalidCursor, decode_cursor, encode_cursor
from app.services.eval_runner import ACTIVE_STATUSES
from app.services.event_validation import canonical_json

router = APIRouter()

NAME_PATTERN = r'^[A-Za-z0-9][A-Za-z0-9._-]*$'
MAX_CASES = 2000
MAX_K = 50
MAX_VERSION = 2147483647


def _storable(value: str) -> str:
    if '\x00' in value:
        raise ValueError('must not contain NUL characters')
    try:
        value.encode('utf-8')
    except UnicodeEncodeError:
        raise ValueError('must not contain unpaired surrogates') from None
    return value


StorableText = Annotated[str, AfterValidator(_storable)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=NAME_PATTERN)]
QueryId = Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=NAME_PATTERN)]
LineageId = Annotated[StorableText, StringConstraints(min_length=1, max_length=200)]
Fact = Annotated[StorableText, StringConstraints(min_length=1, max_length=2000)]
LabelKey = Annotated[StorableText, StringConstraints(min_length=1, max_length=100)]
LabelValue = Annotated[StorableText, StringConstraints(min_length=1, max_length=200)]
Outcome = Literal['answered', 'clarify', 'no_context', 'refused', 'other']


class GoldenCase(BaseModel):
    model_config = ConfigDict(extra='forbid')

    query_id: QueryId
    question: Annotated[StorableText, StringConstraints(min_length=1, max_length=2000)]
    expected_outcome: Outcome | None = None
    expected_lineage_ids: list[LineageId] = Field(default_factory=list, max_length=100)
    required_facts: list[Fact] = Field(default_factory=list, max_length=50)
    labels: dict[LabelKey, LabelValue] = Field(default_factory=dict, max_length=20)

    @field_validator('question')
    @classmethod
    def _question_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError('must not be blank')
        return value

    @field_validator('expected_lineage_ids')
    @classmethod
    def _unique_lineage_ids(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError('must be unique')
        return value


class GoldenSetCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    name: Name
    version: int = Field(ge=1, le=MAX_VERSION)
    k_values: list[int] = Field(default_factory=lambda: list(DEFAULT_K_VALUES), min_length=1, max_length=10)
    cases: list[GoldenCase] = Field(min_length=1, max_length=MAX_CASES)

    @field_validator('k_values')
    @classmethod
    def _valid_k_values(cls, value: list[int]) -> list[int]:
        if any(k < 1 or k > MAX_K for k in value):
            raise ValueError(f'each k must be between 1 and {MAX_K}')
        if len(set(value)) != len(value):
            raise ValueError('must be unique')
        return sorted(value)

    @model_validator(mode='after')
    def _unique_query_ids(self) -> 'GoldenSetCreate':
        query_ids = [case.query_id for case in self.cases]
        if len(set(query_ids)) != len(query_ids):
            raise ValueError('query_id must be unique within a golden set')
        return self


def case_hash(case: GoldenCase) -> str:
    identity = {
        'query_id': case.query_id,
        'question': case.question,
        'expected_outcome': case.expected_outcome,
        'expected_lineage_ids': sorted(case.expected_lineage_ids),
        'required_facts': case.required_facts,
    }
    return hashlib.sha256(canonical_json(identity)).hexdigest()


def golden_set_hash(body: GoldenSetCreate) -> str:
    return hashlib.sha256(canonical_json(body.model_dump(mode='json'))).hexdigest()


def case_view(case: GoldenSetCase) -> dict:
    return {
        'query_id': case.query_id,
        'question': case.question,
        'expected_outcome': case.expected_outcome,
        'expected_lineage_ids': case.expected_lineage_ids,
        'required_facts': case.required_facts,
        'labels': case.labels,
        'case_hash': case.case_hash,
    }


def golden_set_view(golden_set: GoldenSet, *, with_cases: bool, case_count: int | None = None) -> dict:
    view = {
        'id': str(golden_set.id),
        'name': golden_set.name,
        'version': golden_set.version,
        'k_values': golden_set.k_values,
        'content_hash': golden_set.content_hash,
        'case_count': len(golden_set.cases) if case_count is None else case_count,
        'created_at': utc_iso(golden_set.created_at),
    }
    if with_cases:
        view['cases'] = [case_view(case) for case in golden_set.cases]
    return view


def find_golden_set(
    db: Session, tenant_id: str, name: str, version: int, *, for_update: bool = False
) -> GoldenSet | None:
    if not 1 <= version <= MAX_VERSION:
        return None
    query = select(GoldenSet).where(
        GoldenSet.tenant_id == tenant_id, GoldenSet.name == name, GoldenSet.version == version
    )
    return db.scalar(query.with_for_update() if for_update else query)


def golden_set_not_found() -> JSONResponse:
    return error_response(404, 'golden_set_not_found', 'Golden set version not found')


def _decode_list_cursor(cursor: str) -> tuple[str, int]:
    name, version = decode_cursor(cursor, 2)
    if not isinstance(name, str) or not re.fullmatch(NAME_PATTERN, name):
        raise InvalidCursor('invalid cursor')
    if type(version) is not int or not 1 <= version <= MAX_VERSION:
        raise InvalidCursor('invalid cursor')
    return name, version


def _existing_response(existing: GoldenSet, content_hash: str) -> JSONResponse:
    if existing.content_hash != content_hash:
        return error_response(
            409, 'golden_set_conflict', 'This golden set version already exists with different content'
        )
    return JSONResponse(golden_set_view(existing, with_cases=True), status_code=status.HTTP_200_OK)


@router.post('/v1/golden-sets', status_code=status.HTTP_201_CREATED)
def create_golden_set(
    body: GoldenSetCreate,
    principal: Principal = Depends(require_scope('quality:admin')),
    db: Session = Depends(get_db),
):
    content_hash = golden_set_hash(body)
    existing = find_golden_set(db, principal.tenant_id, body.name, body.version)
    if existing is not None:
        return _existing_response(existing, content_hash)
    golden_set = GoldenSet(
        tenant_id=principal.tenant_id,
        name=body.name,
        version=body.version,
        k_values=body.k_values,
        content_hash=content_hash,
        created_by_token_id=principal.token_id,
        cases=[
            GoldenSetCase(
                position=position,
                query_id=case.query_id,
                question=case.question,
                expected_outcome=case.expected_outcome,
                expected_lineage_ids=case.expected_lineage_ids,
                required_facts=case.required_facts,
                labels=case.labels,
                case_hash=case_hash(case),
            )
            for position, case in enumerate(body.cases)
        ],
    )
    db.add(golden_set)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = find_golden_set(db, principal.tenant_id, body.name, body.version)
        if existing is None:
            raise
        return _existing_response(existing, content_hash)
    return JSONResponse(golden_set_view(golden_set, with_cases=True), status_code=status.HTTP_201_CREATED)


@router.get('/v1/golden-sets')
def list_golden_sets(
    name: Name | None = None,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(require_scope('quality:admin')),
    db: Session = Depends(get_db),
):
    query = select(GoldenSet).where(GoldenSet.tenant_id == principal.tenant_id)
    if name is not None:
        query = query.where(GoldenSet.name == name)
    if cursor:
        try:
            after_name, after_version = _decode_list_cursor(cursor)
        except InvalidCursor:
            return error_response(400, 'invalid_cursor', 'Invalid cursor')
        query = query.where(
            or_(
                GoldenSet.name > after_name,
                and_(GoldenSet.name == after_name, GoldenSet.version < after_version),
            )
        )
    rows = db.scalars(query.order_by(GoldenSet.name, GoldenSet.version.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    next_cursor = encode_cursor([page[-1].name, page[-1].version]) if len(rows) > limit else None
    counts = dict(
        db.execute(
            select(GoldenSetCase.golden_set_id, func.count())
            .where(GoldenSetCase.golden_set_id.in_([row.id for row in page]))
            .group_by(GoldenSetCase.golden_set_id)
        ).all()
    )
    items = [golden_set_view(row, with_cases=False, case_count=counts.get(row.id, 0)) for row in page]
    return {'items': items, 'next_cursor': next_cursor}


@router.get('/v1/golden-sets/{name}/{version}')
def get_golden_set(
    name: Name,
    version: int,
    principal: Principal = Depends(require_scope('quality:admin')),
    db: Session = Depends(get_db),
):
    golden_set = find_golden_set(db, principal.tenant_id, name, version)
    if golden_set is None:
        return golden_set_not_found()
    return golden_set_view(golden_set, with_cases=True)


@router.delete('/v1/golden-sets/{name}/{version}', status_code=status.HTTP_204_NO_CONTENT)
def delete_golden_set(
    name: Name,
    version: int,
    principal: Principal = Depends(require_scope('quality:admin')),
    db: Session = Depends(get_db),
):
    golden_set = find_golden_set(db, principal.tenant_id, name, version, for_update=True)
    if golden_set is None:
        return golden_set_not_found()
    if principal.installation_id is not None:
        elsewhere = select(EvalRun.id).where(
            EvalRun.golden_set_id == golden_set.id, EvalRun.installation_id != principal.installation_id
        )
        if db.scalar(elsewhere.limit(1)) is not None:
            return error_response(
                409, 'golden_set_used_elsewhere', 'Other installations have runs of this golden set version'
            )
    in_use = select(EvalRun.id).where(EvalRun.golden_set_id == golden_set.id, EvalRun.status.in_(ACTIVE_STATUSES))
    if db.scalar(in_use.limit(1)) is not None:
        return error_response(409, 'golden_set_in_use', 'A run of this golden set version is queued or running')
    db.execute(select(EvalRun.id).where(EvalRun.golden_set_id == golden_set.id).with_for_update())
    run_ids = select(EvalRun.id).where(EvalRun.golden_set_id == golden_set.id).scalar_subquery()
    without_sync = {'synchronize_session': False}
    dependent = update(EvalRun).where(EvalRun.baseline_id.in_(run_ids))
    db.execute(
        dependent.where(EvalRun.status.in_(ACTIVE_STATUSES)).values(result=INCONCLUSIVE), execution_options=without_sync
    )
    for statement in (
        dependent.values(baseline_id=None),
        delete(EvalResult).where(EvalResult.run_id.in_(run_ids)),
        delete(EvalReport).where(EvalReport.run_id.in_(run_ids)),
        delete(EvalRunCollection).where(EvalRunCollection.run_id.in_(run_ids)),
        delete(EvalRun).where(EvalRun.golden_set_id == golden_set.id),
        delete(GoldenSetCase).where(GoldenSetCase.golden_set_id == golden_set.id),
        delete(GoldenSet).where(GoldenSet.id == golden_set.id),
    ):
        db.execute(statement, execution_options=without_sync)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
