import logging

from anyio import CapacityLimiter, to_thread
from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.events import body_timeout_response, error_response, media_type, read_limited_body
from app.core.auth import Principal, require_scope
from app.core.config import settings
from app.core.db import get_db
from app.services.event_validation import EventRejected, check_credential_match
from app.services.ingest import ingest_event
from app.services.otlp import (
    JSON,
    PROTOBUF,
    RequestTooLarge,
    UndecodableRequest,
    build_response,
    decode_records,
    validate_record,
)

logger = logging.getLogger(__name__)

router = APIRouter()

MAX_REPORTED_REJECTIONS = 5
MAX_PARALLEL_DECODES = 2

_decode_limiter = CapacityLimiter(MAX_PARALLEL_DECODES)


def _decode_or_error(body: bytes, content_encoding: str | None, kind: str) -> list | Response:
    try:
        return decode_records(body, content_encoding, kind, settings.max_request_body_bytes)
    except RequestTooLarge:
        return error_response(413, 'too_large', 'Request body too large')
    except UndecodableRequest as exc:
        return error_response(400, 'undecodable', str(exc))


def _ingest_records(db: Session, records: list, principal: Principal) -> tuple[int, list[str]]:
    rejected = 0
    reasons: list[str] = []
    for index, record in enumerate(records):
        try:
            event = validate_record(record, settings.event_max_bytes)
            check_credential_match(event, tenant_id=principal.tenant_id, installation_id=principal.installation_id)
            ingest_event(db, event, transport='otlp')
        except EventRejected as rejection:
            rejected += 1
            if len(reasons) < MAX_REPORTED_REJECTIONS:
                reasons.append(f'record {index}: {rejection.code}')
    return rejected, reasons


@router.post('/v1/logs', status_code=status.HTTP_200_OK)
async def post_logs(
    request: Request,
    principal: Principal = Depends(require_scope('events:write')),
    db: Session = Depends(get_db),
):
    kind = media_type(request)
    if kind not in (PROTOBUF, JSON):
        return error_response(415, 'unsupported_media_type', f'Content-Type must be {PROTOBUF} or {JSON}')
    try:
        body = await read_limited_body(request, settings.max_request_body_bytes)
    except TimeoutError:
        return body_timeout_response()
    if body is None:
        return error_response(413, 'too_large', 'Request body too large')
    records = await to_thread.run_sync(
        _decode_or_error, body, request.headers.get('content-encoding'), kind, limiter=_decode_limiter
    )
    if isinstance(records, Response):
        return records
    try:
        rejected, reasons = await run_in_threadpool(_ingest_records, db, records, principal)
    except (OperationalError, InterfaceError):
        db.rollback()
        logger.exception('OTLP ingest failed')
        return error_response(503, 'unavailable', 'Storage is unavailable', headers={'Retry-After': '5'})
    if rejected:
        logger.warning('OTLP partial rejection: rejected=%s of %s (%s)', rejected, len(records), '; '.join(reasons))
    message = f'{rejected} of {len(records)} log records rejected: ' + '; '.join(reasons) if rejected else ''
    return Response(build_response(rejected, message, kind), media_type=kind)
