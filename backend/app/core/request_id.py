import logging
import uuid

from starlette.datastructures import MutableHeaders
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)

REQUEST_ID_HEADER = 'X-Request-Id'
REQUEST_ID_KEY = 'request_id'


class RequestIdMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        request_id = uuid.uuid4().hex
        state = scope.setdefault('state', {})
        state[REQUEST_ID_KEY] = request_id
        response_started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal response_started
            if message['type'] == 'http.response.start':
                response_started = True
                headers = MutableHeaders(scope=message)
                headers[REQUEST_ID_HEADER] = request_id
                if message['status'] >= 400:
                    route = getattr(scope.get('route'), 'path', None)
                    logger.info(
                        'request failed: request_id=%s route=%s status=%s', request_id,
                        f"{scope['method']} {route}" if route else None, message['status'],
                    )
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception:
            if not response_started:
                response = PlainTextResponse('Internal Server Error', status_code=500)
                await response(scope, receive, send_with_headers)
            raise
