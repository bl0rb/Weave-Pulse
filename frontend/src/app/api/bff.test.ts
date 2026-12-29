import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { NextRequest } from 'next/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DELETE as relayDelete, GET as relayGet, POST as relayPost } from '@/app/api/pulse/[...path]/route';
import { POST as openReport } from '@/app/api/report/route';
import { DELETE as logout, GET as session, POST as login } from '@/app/api/session/route';
import { openSession, sealSession } from '@/server/session-cookie';
import { SESSION_SECRET, TOKEN, jsonResponse, makeMe } from '@/test-stubs/fixtures';

const RUN_ID = '3f2b8c1e-5d4a-4c6b-9e7f-1a2b3c4d5e6f';
const REPORT_TOKEN = 'report_0123456789abcdefghijklmnop';
const LOCAL = 'http://localhost:3090';
const upstream = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.stubEnv('PULSE_UI_SESSION_SECRET', SESSION_SECRET);
  vi.stubEnv('PULSE_API_BASE_URL', 'http://pulse-api:8000/');
  vi.stubEnv('PULSE_UI_BASE_URL', '');
  upstream.mockReset();
  vi.stubGlobal('fetch', upstream);
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

function call(
  method: string,
  path: string,
  { origin = LOCAL, body, headers = {}, signedIn = true }: {
    origin?: string;
    body?: unknown;
    headers?: Record<string, string>;
    signedIn?: boolean;
  } = {},
): NextRequest {
  const url = new URL(path, origin);
  const secure = url.protocol === 'https:';
  const name = secure ? '__Host-pulse_session' : 'pulse_session';
  return new NextRequest(url, {
    method,
    headers: {
      host: url.host,
      'x-forwarded-proto': url.protocol.slice(0, -1),
      ...(method === 'GET' ? {} : { origin, 'content-type': 'application/json' }),
      ...(signedIn ? { cookie: `${name}=${sealSession(TOKEN, Date.now() + 60_000)}` } : {}),
      ...headers,
    },
    body: method === 'POST' ? JSON.stringify(body ?? {}) : undefined,
  });
}

async function expectNoToken(response: Response): Promise<void> {
  expect(await response.clone().text()).not.toContain(TOKEN);
  expect(JSON.stringify([...response.headers])).not.toContain(TOKEN);
}

describe('login', () => {
  it('validates the token upstream and stores it only in an encrypted cookie', async () => {
    upstream.mockResolvedValue(jsonResponse(makeMe()));
    const response = await login(call('POST', '/api/session', { body: { token: ` ${TOKEN} ` }, signedIn: false }));

    expect(response.status).toBe(200);
    expect(response.headers.get('cache-control')).toBe('no-store');
    expect((await response.clone().json()).me.tenant_id).toBe('demo');
    await expectNoToken(response);
    const [url, init] = upstream.mock.calls[0];
    expect(url).toBe('http://pulse-api:8000/v1/me');
    expect(new Headers(init?.headers).get('authorization')).toBe(`Bearer ${TOKEN}`);

    const cookie = response.headers.get('set-cookie') ?? '';
    expect(cookie).toMatch(/^pulse_session=/);
    expect(cookie).toContain('HttpOnly');
    expect(cookie).toMatch(/SameSite=strict/i);
    expect(cookie).not.toContain('Secure');
    expect(openSession(/^pulse_session=([^;]+)/.exec(cookie)?.[1])).toBe(TOKEN);
  });

  it('sets a Secure host-only cookie over HTTPS', async () => {
    upstream.mockResolvedValue(jsonResponse(makeMe()));
    const response = await login(
      call('POST', '/api/session', { origin: 'https://pulse.example', body: { token: TOKEN }, signedIn: false }),
    );
    const cookie = response.headers.get('set-cookie') ?? '';
    expect(cookie).toMatch(/^__Host-pulse_session=/);
    expect(cookie).toContain('Secure');
    expect(cookie).toContain('Path=/');
    expect(cookie).not.toContain('Domain');
  });

  it('limits the cookie to the remaining token lifetime', async () => {
    const expiresAt = new Date(Date.now() + 3_600_000).toISOString();
    upstream.mockResolvedValue(jsonResponse(makeMe({ expires_at: expiresAt })));
    const response = await login(call('POST', '/api/session', { body: { token: TOKEN }, signedIn: false }));
    const maxAge = Number(/Max-Age=(\d+)/.exec(response.headers.get('set-cookie') ?? '')?.[1]);
    expect(maxAge).toBeGreaterThan(3500);
    expect(maxAge).toBeLessThanOrEqual(3600);
  });

  it.each([
    [401, jsonResponse({ detail: 'Missing or invalid credential' }, 401), 'invalid_token'],
    [403, jsonResponse(makeMe({ scopes: ['events:write'] })), 'no_view_scope'],
    [503, jsonResponse({ detail: 'Storage', code: 'unavailable' }, 503), 'unavailable'],
  ])('answers %i without a cookie', async (status, upstreamResponse, code) => {
    upstream.mockResolvedValue(upstreamResponse);
    const response = await login(call('POST', '/api/session', { body: { token: TOKEN }, signedIn: false }));
    expect(response.status).toBe(status);
    expect((await response.clone().json()).code).toBe(code);
    expect(response.headers.get('set-cookie')).toBeNull();
    await expectNoToken(response);
  });

  it('answers 502 without a cookie when the API sends no readable JSON', async () => {
    for (const body of ['<html>', '{"tenant_id":']) {
      upstream.mockResolvedValue(new Response(body, { status: 200 }));
      const response = await login(call('POST', '/api/session', { body: { token: TOKEN }, signedIn: false }));
      expect(response.status).toBe(502);
      expect((await response.json()).code).toBe('unexpected');
      expect(response.headers.get('set-cookie')).toBeNull();
    }
    upstream.mockResolvedValue(new Response('<html>', { status: 200 }));
    expect((await session(call('GET', '/api/session'))).status).toBe(502);
  });

  it('reports an unreachable API and refuses malformed tokens and plain HTTP on a remote host', async () => {
    upstream.mockRejectedValue(new TypeError('fetch failed'));
    const post = (options: Parameters<typeof call>[2]) => login(call('POST', '/api/session', { signedIn: false, ...options }));
    expect((await post({ body: { token: TOKEN } })).status).toBe(502);
    upstream.mockClear();
    expect((await post({ body: { token: 'pulse_a\nb' } })).status).toBe(400);
    expect((await post({ body: { token: 7 } })).status).toBe(400);
    const remote = await post({ origin: 'http://pulse.example', body: { token: TOKEN } });
    expect(await remote.json()).toMatchObject({ code: 'insecure_connection' });
    expect(upstream).not.toHaveBeenCalled();
  });
});

describe('login body limit', () => {
  const send = (body: BodyInit, headers: Record<string, string> = {}) =>
    login(
      new NextRequest(`${LOCAL}/api/session`, {
        method: 'POST',
        headers: { host: 'localhost:3090', origin: LOCAL, 'content-type': 'application/json', ...headers },
        body,
        duplex: 'half',
      }),
    );

  it('refuses a declared or streamed body above the limit without calling the API', async () => {
    const oversized = JSON.stringify({ token: TOKEN, padding: 'x'.repeat(5000) });
    expect((await send(oversized, { 'content-length': String(oversized.length) })).status).toBe(413);
    let pulled = 0;
    const endless = new ReadableStream<Uint8Array>({
      pull(controller) {
        pulled += 1;
        controller.enqueue(new Uint8Array(1024));
      },
    });
    expect((await send(endless)).status).toBe(413);
    expect(pulled).toBeLessThan(20);
    expect(upstream).not.toHaveBeenCalled();
  });

  it('answers invalid JSON like an invalid token', async () => {
    for (const body of ['{', 'null', '[]', '']) expect((await send(body)).status).toBe(400);
  });
});

describe('session', () => {
  it('reports the caller, or null when nobody is signed in', async () => {
    upstream.mockResolvedValue(jsonResponse(makeMe()));
    const active = await session(call('GET', '/api/session'));
    expect((await active.clone().json()).me.scopes).toContain('answers:read');
    await expectNoToken(active);
    expect(await (await session(call('GET', '/api/session', { signedIn: false }))).json()).toEqual({ me: null });
  });

  it('clears the cookie of a revoked token and on logout', async () => {
    upstream.mockResolvedValue(jsonResponse({ detail: 'invalid' }, 401));
    const revoked = await session(call('GET', '/api/session'));
    expect(await revoked.clone().json()).toEqual({ me: null });
    expect(revoked.headers.get('set-cookie')).toMatch(/^pulse_session=;.*Max-Age=0/);
    expect((await logout(call('DELETE', '/api/session'))).headers.get('set-cookie')).toMatch(/Max-Age=0/);
  });
});

describe('relay', () => {
  it('forwards allowed reads with the credential and relays only the JSON body', async () => {
    upstream.mockResolvedValue(
      new Response('{"items":[],"next_cursor":null}', {
        headers: { 'Content-Type': 'application/json', 'X-Echo': `Bearer ${TOKEN}`, 'Set-Cookie': 'a=b' },
      }),
    );
    const response = await relayGet(call('GET', '/api/pulse/answers?limit=5&from=2026-12-01T00%3A00%3A00Z'));
    expect(response.status).toBe(200);
    expect(upstream.mock.calls[0][0]).toBe('http://pulse-api:8000/v1/answers?limit=5&from=2026-12-01T00%3A00%3A00Z');
    expect(new Headers(upstream.mock.calls[0][1]?.headers).get('authorization')).toBe(`Bearer ${TOKEN}`);
    expect(response.headers.get('set-cookie')).toBeNull();
    await expectNoToken(response);
  });

  it.each([
    ['GET', '/api/pulse/events'],
    ['POST', '/api/pulse/events'],
    ['POST', '/api/pulse/logs'],
    ['POST', '/api/pulse/answers'],
    ['GET', '/api/pulse/answers/not-a-uuid'],
    ['GET', '/api/pulse/golden-sets/a%2F..%2Fevents/1'],
    ['GET', '/api/pulse/answers/'],
    ['GET', `/api/pulse/eval/runs/${RUN_ID}/cancel`],
    ['DELETE', '/api/pulse/golden-sets'],
    ['DELETE', '/api/pulse/golden-sets/support'],
    ['DELETE', `/api/pulse/eval/runs/${RUN_ID}`],
    ['DELETE', `/api/pulse/answers/${RUN_ID}`],
  ])('does not relay %s %s', async (method, path) => {
    const response = await { GET: relayGet, POST: relayPost, DELETE: relayDelete }[method]!(call(method, path));
    expect(response.status).toBe(404);
    expect(upstream).not.toHaveBeenCalled();
  });

  it('forwards mutations with their body', async () => {
    upstream.mockResolvedValue(jsonResponse({ run_id: RUN_ID, status: 'queued' }, 202));
    const response = await relayPost(call('POST', '/api/pulse/eval/runs', { body: { bot_id: 'b' } }));
    expect(response.status).toBe(202);
    const init = upstream.mock.calls[0][1];
    expect(init?.method).toBe('POST');
    expect(Buffer.from(init?.body as ArrayBuffer).toString()).toBe('{"bot_id":"b"}');
  });

  it('relays golden set versions up to the largest integer', async () => {
    upstream.mockImplementation(async () => jsonResponse({ name: 'support' }));
    for (const version of [1, 2026122201, 2147483647]) {
      const response = await relayGet(call('GET', `/api/pulse/golden-sets/support/${version}`));
      expect(response.status).toBe(200);
      expect(upstream.mock.lastCall?.[0]).toBe(`http://pulse-api:8000/v1/golden-sets/support/${version}`);
    }
    expect((await relayGet(call('GET', '/api/pulse/golden-sets/support/21474836470'))).status).toBe(404);
  });

  it('deletes a golden set version and relays a refusal', async () => {
    upstream.mockResolvedValue(new Response(null, { status: 204 }));
    const deleted = await relayDelete(call('DELETE', '/api/pulse/golden-sets/support/2'));
    expect(deleted.status).toBe(204);
    expect(upstream.mock.calls[0][0]).toBe('http://pulse-api:8000/v1/golden-sets/support/2');
    expect(upstream.mock.calls[0][1]).toMatchObject({ method: 'DELETE', body: undefined });
    upstream.mockResolvedValue(jsonResponse({ detail: 'busy', code: 'golden_set_in_use' }, 409));
    const refused = await relayDelete(call('DELETE', '/api/pulse/golden-sets/support/2'));
    expect(refused.status).toBe(409);
    expect(await refused.json()).toMatchObject({ code: 'golden_set_in_use' });
    upstream.mockResolvedValue(jsonResponse({ detail: 'Scope quality:admin required' }, 403));
    const forbidden = await relayDelete(call('DELETE', '/api/pulse/golden-sets/support/2'));
    expect(await forbidden.json()).toMatchObject({ code: 'scope_required' });
  });

  describe('requests cancelled by the browser', () => {
    const cancellable = () => {
      const controller = new AbortController();
      const request = new NextRequest(call('GET', '/api/pulse/answers'), { signal: controller.signal });
      return { controller, request };
    };

    it('ends quietly while the API has not answered', async () => {
      const { controller, request } = cancellable();
      upstream.mockImplementation(
        (_, init) =>
          new Promise((_, reject) => init?.signal?.addEventListener('abort', () => reject(init.signal?.reason))),
      );
      const response = relayGet(request);
      await vi.waitFor(() => expect(upstream).toHaveBeenCalled());
      controller.abort();
      expect((await response).status).toBe(499);
    });

    it('ends quietly while the answer is being read', async () => {
      const { controller, request } = cancellable();
      upstream.mockImplementation(async () => {
        const body = new ReadableStream({
          pull(stream) {
            controller.abort();
            stream.error(new DOMException('aborted', 'AbortError'));
          },
        });
        return new Response(body, { status: 200 });
      });
      expect((await relayGet(request)).status).toBe(499);
    });

    it('still reports other failures', async () => {
      upstream.mockRejectedValue(new TypeError('fetch failed'));
      expect((await relayGet(call('GET', '/api/pulse/answers'))).status).toBe(502);
    });
  });

  it('requires a session and drops it when the token is no longer valid', async () => {
    const anonymous = await relayGet(call('GET', '/api/pulse/me', { signedIn: false }));
    expect(anonymous.status).toBe(401);
    expect(upstream).not.toHaveBeenCalled();
    upstream.mockResolvedValue(jsonResponse({ detail: 'Missing or invalid credential' }, 401));
    const expired = await relayGet(call('GET', '/api/pulse/me'));
    expect(await expired.clone().json()).toMatchObject({ code: 'session_expired' });
    expect(expired.headers.get('set-cookie')).toMatch(/Max-Age=0/);
  });

  it('normalises upstream errors', async () => {
    upstream.mockResolvedValue(jsonResponse({ detail: 'Scope answers:read required' }, 403));
    expect(await (await relayGet(call('GET', '/api/pulse/answers'))).json()).toMatchObject({ code: 'scope_required' });
    upstream.mockResolvedValue(jsonResponse({ detail: [{ loc: ['query', 'limit'], msg: 'too big' }] }, 422));
    expect(await (await relayGet(call('GET', '/api/pulse/answers'))).json()).toEqual({
      code: 'validation_error',
      detail: 'limit: too big',
    });
    upstream.mockResolvedValue(new Response('<html>', { status: 200 }));
    expect((await relayGet(call('GET', '/api/pulse/answers'))).status).toBe(502);
  });

  it('rejects oversized bodies before calling the API', async () => {
    const response = await relayPost(
      call('POST', '/api/pulse/golden-sets', { headers: { 'content-length': String(9 * 1024 * 1024) } }),
    );
    expect(response.status).toBe(413);
    expect(upstream).not.toHaveBeenCalled();
  });
});

describe('public report', () => {
  it('reads a report with the link token only', async () => {
    upstream.mockResolvedValue(jsonResponse({ golden_set: 'support' }));
    const response = await openReport(call('POST', '/api/report', { body: { token: REPORT_TOKEN } }));
    expect(await response.json()).toEqual({ golden_set: 'support' });
    expect(response.headers.get('cache-control')).toBe('no-store');
    const [url, init] = upstream.mock.calls[0];
    expect(url).toBe('http://pulse-api:8000/v1/report');
    expect(new Headers(init?.headers).get('authorization')).toBe(`Bearer ${REPORT_TOKEN}`);
  });

  it('answers 502 when the API sends no readable JSON', async () => {
    upstream.mockResolvedValue(new Response('<html>', { status: 200 }));
    const response = await openReport(call('POST', '/api/report', { body: { token: REPORT_TOKEN }, signedIn: false }));
    expect(response.status).toBe(502);
    expect((await response.json()).code).toBe('unexpected');
  });

  it('never forwards anything but a report token', async () => {
    const open = (token: unknown) =>
      openReport(call('POST', '/api/report', { body: { token }, signedIn: false }));
    for (const token of [TOKEN, '', 'report_', 'report_0123456789 abcdefghijkl', 7, undefined]) {
      expect((await open(token)).status).toBe(404);
    }
    expect(upstream).not.toHaveBeenCalled();
    upstream.mockResolvedValue(jsonResponse({ code: 'report_not_found', detail: 'x' }, 404));
    expect((await open(REPORT_TOKEN)).status).toBe(404);
  });
});

describe('cross-site protection', () => {
  const MUTATIONS: Record<string, (headers: Record<string, string>) => Promise<Response>> = {
    'POST session': (headers) => login(call('POST', '/api/session', { body: { token: TOKEN }, headers })),
    'DELETE session': (headers) => logout(call('DELETE', '/api/session', { headers })),
    'POST pulse/[...path]': (headers) =>
      relayPost(call('POST', `/api/pulse/eval/runs/${RUN_ID}/cancel`, { headers })),
    'POST report': (headers) => openReport(call('POST', '/api/report', { body: { token: REPORT_TOKEN }, headers })),
    'DELETE pulse/[...path]': (headers) =>
      relayDelete(call('DELETE', '/api/pulse/golden-sets/support/2', { headers })),
  };

  it('covers every mutating handler', () => {
    const root = fileURLToPath(new URL('.', import.meta.url));
    const handlers = readdirSync(root, { recursive: true, encoding: 'utf8' })
      .filter((file) => file.endsWith('route.ts'))
      .flatMap((file) =>
        [...readFileSync(join(root, file), 'utf8').matchAll(/export async function (POST|PUT|PATCH|DELETE)\b/g)].map(
          (match) => `${match[1]} ${file.replace(/\/route\.ts$/, '')}`,
        ),
      );
    expect(handlers.sort()).toEqual(Object.keys(MUTATIONS).sort());
  });

  it.each(Object.entries(MUTATIONS))('guards %s', async (_, send) => {
    expect((await send({ origin: 'https://evil.example' })).status).toBe(403);
    expect((await send({ origin: 'null' })).status).toBe(403);
    expect((await send({ 'content-type': 'text/plain' })).status).toBe(415);
    expect(upstream).not.toHaveBeenCalled();
  });

  it('accepts the configured public origin and requires a browser signal without Origin', async () => {
    vi.stubEnv('PULSE_UI_BASE_URL', 'https://pulse.example/ui');
    const request = (headers: Record<string, string>) =>
      logout(new NextRequest('http://internal:3000/api/session', { method: 'DELETE', headers: { host: 'internal:3000', 'content-type': 'application/json', ...headers } }));
    expect((await request({ origin: 'https://pulse.example' })).status).toBe(200);
    expect((await request({ 'sec-fetch-site': 'same-origin' })).status).toBe(200);
    expect((await request({ 'sec-fetch-site': 'cross-site' })).status).toBe(403);
    expect((await request({})).status).toBe(403);
  });
});
