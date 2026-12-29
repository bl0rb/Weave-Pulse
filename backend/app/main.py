import logging

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg.errors import ReadOnlySqlTransaction
from sqlalchemy import text
from sqlalchemy.exc import InterfaceError, InternalError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.analytics import router as analytics_router
from app.api.answers import router as answers_router
from app.api.eval import router as eval_router
from app.api.events import error_response
from app.api.events import router as events_router
from app.api.golden_sets import router as golden_sets_router
from app.api.me import router as me_router
from app.api.otlp import router as otlp_router
from app.api.reports import router as reports_router
from app.core.config import require_secure_secret_key, settings
from app.core.db import get_db
from app.core.request_id import RequestIdMiddleware
from app.core.version import pulse_version
from app.schemas.health import HealthResponse

require_secure_secret_key(settings)


class _BodyTooLarge(HTTPException):
    def __init__(self) -> None:
        super().__init__(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail='Request body too large')


class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        limit = settings.max_request_body_bytes
        for name, value in scope['headers']:
            if name == b'content-length' and value.isdigit() and int(value) > limit:
                await self._reject(scope, receive, send)
                return

        received = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message['type'] == 'http.request':
                received += len(message.get('body', b''))
                if received > limit:
                    raise _BodyTooLarge()
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message['type'] == 'http.response.start':
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLarge:
            if response_started:
                raise
            await self._reject(scope, receive, send)

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send) -> None:
        response = JSONResponse(
            {'detail': 'Request body too large', 'code': 'too_large'}, status_code=status.HTTP_413_CONTENT_TOO_LARGE
        )
        await response(scope, receive, send)


def api_docs_urls(enabled: bool) -> dict[str, str | None]:
    if enabled:
        return {'docs_url': '/docs', 'redoc_url': '/redoc', 'openapi_url': '/openapi.json'}
    return {'docs_url': None, 'redoc_url': None, 'openapi_url': None}


app = FastAPI(title=settings.app_name, **api_docs_urls(settings.api_docs_enabled))
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(RequestIdMiddleware)
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s %(message)s')
logger = logging.getLogger(__name__)


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError) -> Response:
    try:
        return await request_validation_exception_handler(request, exc)
    except ValueError:
        errors = [{key: error[key] for key in ('type', 'loc', 'msg')} for error in exc.errors()]
        return JSONResponse({'detail': errors}, status_code=status.HTTP_422_UNPROCESSABLE_CONTENT)


@app.exception_handler(OperationalError)
@app.exception_handler(InterfaceError)
@app.exception_handler(PoolTimeoutError)
async def storage_unavailable(request: Request, exc: Exception) -> Response:
    logger.error('storage unavailable on %s %s: %s', request.method, request.url.path, type(exc).__name__)
    return error_response(503, 'unavailable', 'Storage is unavailable', headers={'Retry-After': '5'})


@app.exception_handler(InternalError)
async def storage_read_only(request: Request, exc: InternalError) -> Response:
    if not isinstance(exc.orig, ReadOnlySqlTransaction):
        raise exc
    return await storage_unavailable(request, exc)


@app.get('/live', response_model=HealthResponse)
async def liveness() -> HealthResponse:
    return HealthResponse(status='healthy', version=pulse_version())


@app.get('/health', response_model=HealthResponse)
def healthcheck(db: Session = Depends(get_db)) -> HealthResponse:
    db.execute(text('SELECT 1'))
    return HealthResponse(status='healthy', version=pulse_version())


app.include_router(events_router)
app.include_router(otlp_router)
app.include_router(analytics_router)
app.include_router(answers_router)
app.include_router(golden_sets_router)
app.include_router(eval_router)
app.include_router(reports_router)
app.include_router(me_router)
