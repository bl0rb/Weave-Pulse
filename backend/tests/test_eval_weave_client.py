import json
import uuid

import httpx
import pytest

from app.services import weave_client
from app.services.weave_client import (
    PURPOSE_HEADER,
    WeaveClient,
    WeaveIndeterminate,
    WeaveInvalidResponse,
    WeaveRateLimited,
    WeaveUnavailable,
)

SEARCH_BODY = json.dumps({'results': [], 'trace': {}}).encode('utf-8')


class SlowBody(httpx.SyncByteStream):
    def __init__(self, clock: dict, chunks: list[bytes], seconds_per_chunk: float) -> None:
        self.clock = clock
        self.chunks = chunks
        self.seconds_per_chunk = seconds_per_chunk
        self.sent = 0

    def __iter__(self):
        for chunk in self.chunks:
            self.clock['now'] += self.seconds_per_chunk
            self.sent += 1
            yield chunk


@pytest.fixture
def clock(monkeypatch) -> dict:
    now = {'now': 100.0}
    monkeypatch.setattr(weave_client.time, 'monotonic', lambda: now['now'])
    return now


def _client(response: httpx.Response, timeout_seconds: float = 10.0) -> WeaveClient:
    transport = httpx.MockTransport(lambda request: response)
    return WeaveClient('https://weave.test', 'token', timeout_seconds=timeout_seconds, transport=transport)


def _search(client: WeaveClient):
    return client.search('Frage', final_k=5, run_id=uuid.uuid4(), query_id='q1')


def _chat(client: WeaveClient, *, retry_safe: bool):
    return client.chat('Frage', bot_id='bot', run_id=uuid.uuid4(), query_id='q1', retry_safe=retry_safe)


def test_timeout_limits_the_total_duration(clock):
    body = SlowBody(clock, [bytes([byte]) for byte in SEARCH_BODY], 1.0)
    with _client(httpx.Response(200, stream=body)) as client, pytest.raises(WeaveUnavailable, match='timeout'):
        _search(client)
    assert body.sent == 11


def test_total_timeout_of_an_unmarked_chat_is_indeterminate(clock):
    body = SlowBody(clock, [b' '] * 20, 1.0)
    with _client(httpx.Response(200, stream=body)) as client, pytest.raises(WeaveIndeterminate) as caught:
        _chat(client, retry_safe=False)
    assert caught.value.code == 'timeout'


def test_slow_response_within_the_timeout_is_accepted(clock):
    chunks = [SEARCH_BODY[:5], SEARCH_BODY[5:]]
    with _client(httpx.Response(200, stream=SlowBody(clock, chunks, 5.0))) as client:
        assert _search(client).latency_ms == 10000


def test_response_above_the_size_limit_is_invalid(clock, monkeypatch):
    monkeypatch.setattr(weave_client, 'MAX_RESPONSE_BYTES', 1000)
    body = SlowBody(clock, [b'x' * 400] * 50, 0.0)
    response = httpx.Response(200, headers={PURPOSE_HEADER: 'benchmark'}, stream=body)
    with _client(response) as client, pytest.raises(WeaveInvalidResponse) as caught:
        _search(client)
    assert body.sent == 3
    assert caught.value.purpose == 'benchmark'


def test_status_of_an_oversized_error_response_still_counts(clock, monkeypatch):
    monkeypatch.setattr(weave_client, 'MAX_RESPONSE_BYTES', 10)
    response = httpx.Response(429, headers={'Retry-After': '7'}, stream=SlowBody(clock, [b'x' * 50], 0.0))
    with _client(response) as client, pytest.raises(WeaveRateLimited) as caught:
        _search(client)
    assert caught.value.retry_after == 7.0
