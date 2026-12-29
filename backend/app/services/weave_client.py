import json
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

RUN_ID_HEADER = 'X-Weave-Run-Id'
QUERY_ID_HEADER = 'X-Weave-Query-Id'
PURPOSE_HEADER = 'X-Weave-Purpose'
BENCHMARK_PURPOSE = 'benchmark'
BENCHMARK_NOT_ALLOWED = 'benchmark_not_allowed'
OUTCOMES = frozenset({'answered', 'clarify', 'no_context', 'refused', 'other'})
DEFAULT_TIMEOUT_SECONDS = 900.0
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
SEARCH_CANDIDATES = 50
UNSENT_TRANSPORT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)
INDETERMINATE_STATUS_CODES = (500, 504)
SEARCH_FAILURE_FLAGS = ('embedding_error', 'rerank_error')
VECTOR_STORE_FAILURE = 'fulltext_only'
SEARCH_FAILURES = frozenset(
    {*SEARCH_FAILURE_FLAGS, VECTOR_STORE_FAILURE, 'timeout', 'semantic_only', 'rerank_skipped_timeout'}
)


class WeaveError(Exception):
    code = 'weave_error'
    purpose: str | None = None

    def __init__(self, detail: str = '') -> None:
        super().__init__(detail or self.code)


class WeaveRetryable(WeaveError):
    code = 'weave_unavailable'

    def __init__(self, detail: str = '', retry_after: float | None = None) -> None:
        super().__init__(detail)
        self.retry_after = retry_after


class WeaveRateLimited(WeaveRetryable):
    code = 'rate_limited'


class WeaveUnavailable(WeaveRetryable):
    code = 'weave_unavailable'


class WeaveAuthFailed(WeaveError):
    code = 'weave_auth_failed'


class WeaveRejected(WeaveError):
    code = 'weave_rejected'

    def __init__(self, status_code: int) -> None:
        super().__init__(f'HTTP {status_code}')
        self.status_code = status_code


class WeaveInvalidResponse(WeaveError):
    code = 'weave_invalid_response'


class WeaveBenchmarkUnsupported(WeaveError):
    code = 'benchmark_unsupported'


class WeaveIndeterminate(WeaveError):
    def __init__(self, code: str, detail: str = '') -> None:
        self.code = code
        super().__init__(detail or code)


def parse_retry_after(value: str | None, now: datetime | None = None) -> float | None:
    if value is None:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return max((moment - (now or datetime.now(timezone.utc))).total_seconds(), 0.0)


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _version(value: object) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    return _text(value)


def _rank(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


@dataclass
class SearchMeasurement:
    hits: list[dict]
    latency_ms: int
    versions: dict = field(default_factory=dict)
    purpose: str | None = None
    failure: str | None = None


@dataclass
class ChatMeasurement:
    answer_id: uuid.UUID | None
    outcome: str | None
    context: list[dict] | None
    latency_ms: int
    versions: dict = field(default_factory=dict)
    purpose: str | None = None
    failure: str | None = None


def response_purpose(response: httpx.Response) -> str | None:
    value = (response.headers.get(PURPOSE_HEADER) or '').strip().lower()
    return value or None


def search_hits(body: dict) -> list[dict]:
    results = body.get('results')
    if not isinstance(results, list):
        raise WeaveInvalidResponse('search response without results')
    hits = []
    for item in results:
        source = _dict(_dict(item).get('source'))
        hits.append({
            'rank': _rank(_dict(item).get('rank')),
            'lineage_id': _text(source.get('lineage_id')),
            'document_id': _text(source.get('document_id')),
            'citation_id': _text(source.get('citation_id')),
            'collection': _text(source.get('collection')),
            'document_version': _version(source.get('document_version')),
        })
    return hits


def chat_context(trace: dict) -> list[dict] | None:
    retrieval = trace.get('retrieval')
    if not isinstance(retrieval, dict) or 'n8n_ms' in _dict(trace.get('timings_ms')):
        return None
    hits = retrieval.get('hits')
    if not isinstance(hits, list):
        return None
    context = []
    for hit in hits:
        hit = _dict(hit)
        if hit.get('used') is not True:
            continue
        context.append({
            'rank': _rank(hit.get('rank')),
            'lineage_id': _text(hit.get('lineage_id')),
            'document_id': _text(hit.get('document_id')),
            'citation_id': _text(hit.get('citation_id')),
            'collection': _text(hit.get('collection')),
            'document_version': _version(hit.get('document_version')),
            'cited': hit.get('cited') if isinstance(hit.get('cited'), bool) else None,
        })
    return context


def search_failure(trace: dict) -> str | None:
    degraded = _text(trace.get('degraded'))
    if degraded in SEARCH_FAILURES:
        return degraded
    return next((flag for flag in SEARCH_FAILURE_FLAGS if trace.get(flag) is True), None)


def chat_model(trace: dict) -> str | None:
    sections = trace.get('sections')
    if isinstance(sections, list) and sections:
        models = {_dict(section).get('model') for section in sections}
        return _text(models.pop()) if len(models) == 1 else None
    return _text(trace.get('model'))


def chat_versions(trace: dict) -> dict:
    search = _dict(_dict(trace.get('retrieval')).get('search'))
    return {
        'index_version': _text(search.get('index_version')),
        'model': chat_model(trace),
        'bot_version': _text(trace.get('bot_version')),
        'rerank_provider': _text(search.get('rerank_provider')),
        'rerank_model': _text(search.get('rerank_model')),
        'embedding_model': _text(search.get('embedding_model')),
        'router_mode': _text(trace.get('router_mode')),
    }


def _error_detail(content: bytes | None) -> object:
    if content is None:
        return None
    try:
        body = json.loads(content)
    except ValueError:
        return None
    return body.get('detail') if isinstance(body, dict) else None


def _answer_id(value: object) -> uuid.UUID | None:
    if not isinstance(value, str):
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


class WeaveClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._timeout_seconds = timeout_seconds
        self._http = httpx.Client(
            base_url=base_url.rstrip('/'),
            headers={'Authorization': f'Bearer {token}', 'Accept': 'application/json'},
            timeout=timeout_seconds,
            transport=transport,
            follow_redirects=False,
        )

    def __enter__(self) -> 'WeaveClient':
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def _post(
        self, path: str, payload: dict, run_id: uuid.UUID, query_id: str, *, retry_safe: bool = True
    ) -> tuple[dict, int, str | None]:
        headers = {RUN_ID_HEADER: str(run_id), QUERY_ID_HEADER: query_id}
        started = time.monotonic()
        try:
            with self._http.stream('POST', path, json=payload, headers=headers) as response:
                content = self._read(response, started + self._timeout_seconds)
        except httpx.TransportError as exc:
            timeout = isinstance(exc, httpx.TimeoutException)
            if not retry_safe and not isinstance(exc, UNSENT_TRANSPORT_ERRORS):
                raise WeaveIndeterminate('timeout' if timeout else 'transport_error', type(exc).__name__) from exc
            raise WeaveUnavailable('timeout' if timeout else type(exc).__name__) from exc
        latency_ms = int((time.monotonic() - started) * 1000)
        purpose = response_purpose(response)
        try:
            body = self._body(response, content, retry_safe)
        except WeaveError as exc:
            exc.purpose = purpose
            raise
        return body, latency_ms, purpose

    @staticmethod
    def _read(response: httpx.Response, deadline: float) -> bytes | None:
        content = bytearray()
        for chunk in response.iter_bytes():
            if time.monotonic() > deadline:
                raise httpx.ReadTimeout('total timeout exceeded')
            content += chunk
            if len(content) > MAX_RESPONSE_BYTES:
                return None
        return bytes(content)

    @staticmethod
    def _body(response: httpx.Response, content: bytes | None, retry_safe: bool) -> dict:
        status_code = response.status_code
        if not retry_safe and status_code in INDETERMINATE_STATUS_CODES:
            raise WeaveIndeterminate(f'server_error:{status_code}', f'HTTP {status_code}')
        if status_code == 429:
            raise WeaveRateLimited('HTTP 429', parse_retry_after(response.headers.get('retry-after')))
        if status_code == 403 and _error_detail(content) == BENCHMARK_NOT_ALLOWED:
            raise WeaveBenchmarkUnsupported(BENCHMARK_NOT_ALLOWED)
        if status_code in (401, 403):
            raise WeaveAuthFailed(f'HTTP {status_code}')
        if status_code == 408 or status_code >= 500:
            raise WeaveUnavailable(f'HTTP {status_code}', parse_retry_after(response.headers.get('retry-after')))
        if status_code != 200:
            raise WeaveRejected(status_code)
        if content is None:
            raise WeaveInvalidResponse('response is too large')
        try:
            body = json.loads(content)
        except ValueError as exc:
            raise WeaveInvalidResponse('response is not JSON') from exc
        if not isinstance(body, dict):
            raise WeaveInvalidResponse('response is not an object')
        return body

    def search(self, question: str, *, final_k: int, run_id: uuid.UUID, query_id: str) -> SearchMeasurement:
        payload = {'query': question, 'top_k': SEARCH_CANDIDATES, 'final_k': final_k, 'dedupe': 'document'}
        body, latency_ms, purpose = self._post('/v1/search', payload, run_id, query_id)
        try:
            hits = search_hits(body)
        except WeaveInvalidResponse as exc:
            exc.purpose = purpose
            raise
        trace = _dict(body.get('trace'))
        versions = {
            'search_index_version': _text(trace.get('index_version')),
            'search_api_version': _version(body.get('api_version')),
        }
        return SearchMeasurement(
            hits=hits, latency_ms=latency_ms, versions=versions, purpose=purpose, failure=search_failure(trace)
        )

    def chat(
        self, question: str, *, bot_id: str, run_id: uuid.UUID, query_id: str, retry_safe: bool = False
    ) -> ChatMeasurement:
        body, latency_ms, purpose = self._post(
            '/v1/chat', {'bot_id': bot_id, 'message': question}, run_id, query_id, retry_safe=retry_safe
        )
        trace = _dict(body.get('trace'))
        outcome = trace.get('outcome')
        return ChatMeasurement(
            answer_id=_answer_id(body.get('answer_id')),
            outcome=outcome if outcome in OUTCOMES else None,
            context=chat_context(trace),
            latency_ms=latency_ms,
            versions=chat_versions(trace),
            purpose=purpose,
            failure=search_failure(_dict(_dict(trace.get('retrieval')).get('search'))),
        )
