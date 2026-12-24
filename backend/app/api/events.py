import asyncio
import logging

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.auth import Principal, require_scope
from app.core.config import settings
from app.core.db import get_db
from app.schemas.events import EventAccepted, EventError
from app.services.event_validation import (
    EventRejected,
    check_credential_match,
    parse_event_json,
    validate_envelope,
)
from app.services.ingest import ACCEPTED, ingest_event

logger = logging.getLogger(__name__)

router = APIRouter()

IDEMPOTENCY_HEADER = 'Idempotency-Key'


def error_response(status_code: int, code: str, detail: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({'detail': detail, 'code': code}, status_code=status_code, headers=headers)


def media_type(request: Request) -> str:
    return request.headers.get('content-type', '').split(';', 1)[0].strip().lower()


def body_timeout_response() -> JSONResponse:
    return error_response(
        503, 'body_timeout', 'Request body was not received in time', headers={'Retry-After': '5', 'Connection': 'close'}
    )


async def read_limited_body(request: Request, limit: int) -> bytes | None:
    declared = request.headers.get('content-length')
    if declared is not None and declared.isdigit() and int(declared) > limit:
        return None
    chunks: list[bytes] = []
    received = 0
    async with asyncio.timeout(settings.request_body_timeout_seconds):
        async for chunk in request.stream():
            received += len(chunk)
            if received > limit:
                return None
            chunks.append(chunk)
    return b''.join(chunks)


@router.post(
    '/v1/events',
    status_code=status.HTTP_202_ACCEPTED,
    response_model=EventAccepted,
    responses={
        200: {'model': EventAccepted},
        400: {'model': EventError},
        401: {'model': EventError},
        403: {'model': EventError},
        409: {'model': EventError},
        413: {'model': EventError},
        415: {'model': EventError},
        422: {'model': EventError},
        503: {'model': EventError},
    },
)
async def post_event(
    request: Request,
    principal: Principal = Depends(require_scope('events:write')),
    db: Session = Depends(get_db),
):
    if media_type(request) != 'application/json':
        return error_response(415, 'unsupported_media_type', 'Content-Type must be application/json')
    idempotency_key = request.headers.get(IDEMPOTENCY_HEADER, '').strip()
    if not idempotency_key:
        return error_response(400, 'missing_idempotency_key', f'{IDEMPOTENCY_HEADER} header is required')
    try:
        body = await read_limited_body(request, settings.event_max_bytes)
    except TimeoutError:
        return body_timeout_response()
    if body is None:
        return error_response(413, 'too_large', f'Event exceeds {settings.event_max_bytes} bytes')
    try:
        envelope = parse_event_json(body)
        if idempotency_key != envelope.get('event_id'):
            raise EventRejected(400, 'idempotency_key_mismatch', f'{IDEMPOTENCY_HEADER} must equal event_id')
        event = validate_envelope(envelope)
        check_credential_match(event, tenant_id=principal.tenant_id, installation_id=principal.installation_id)
        result = await run_in_threadpool(ingest_event, db, event, transport='http')
    except EventRejected as rejection:
        return error_response(rejection.status_code, rejection.code, rejection.message)
    except (OperationalError, InterfaceError):
        db.rollback()
        logger.exception('event ingest failed')
        return error_response(503, 'unavailable', 'Storage is unavailable', headers={'Retry-After': '5'})
    status_code = status.HTTP_202_ACCEPTED if result.status == ACCEPTED else status.HTTP_200_OK
    return JSONResponse({'event_id': str(result.event_id), 'status': result.status}, status_code=status_code)
