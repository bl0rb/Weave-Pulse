import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { TOKEN } from '@/test-stubs/fixtures';
import { fetchPulse } from './pulse-server';

const upstream = vi.fn<typeof fetch>();
const log = vi.fn();

beforeEach(() => {
  vi.stubGlobal('fetch', upstream);
  vi.spyOn(console, 'error').mockImplementation(log);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  upstream.mockReset();
  log.mockReset();
});

const connectionError = (code: string) =>
  new TypeError('fetch failed', { cause: Object.assign(new Error(`${code} ${TOKEN}`), { code }) });

it.each([
  ['a refused connection', connectionError('ECONNREFUSED'), 'TypeError ECONNREFUSED'],
  ['an unknown host', connectionError('ENOTFOUND'), 'TypeError ENOTFOUND'],
  ['a timeout', new DOMException('timed out', 'TimeoutError'), 'TimeoutError'],
])('logs the cause of %s without credentials or filters', async (_, error, cause) => {
  upstream.mockRejectedValue(error);
  await expect(fetchPulse(TOKEN, '/v1/answers?user_id=alice', { method: 'POST' })).rejects.toMatchObject({
    status: 502,
    code: 'api_unreachable',
  });
  expect(log.mock.calls).toEqual([[`Pulse API unreachable: POST /v1/answers: ${cause}`]]);
});

it('does not log a request cancelled by the caller', async () => {
  const controller = new AbortController();
  upstream.mockImplementation(async () => {
    controller.abort();
    throw controller.signal.reason;
  });
  await expect(fetchPulse(TOKEN, '/v1/answers', { signal: controller.signal })).rejects.toMatchObject({
    name: 'AbortError',
  });
  expect(log).not.toHaveBeenCalled();
});
