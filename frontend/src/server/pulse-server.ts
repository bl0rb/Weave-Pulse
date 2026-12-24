import 'server-only';
import { createPulseApi, type PulseApi, type PulseRequestInit } from '@/lib/pulse-api';
import { PulseApiError, readPulseResponse } from '@/lib/pulse-error';
import type { Health } from '@/lib/pulse-types';
import { apiBaseUrl } from './config';

export const UPSTREAM_TIMEOUT_MS = 30_000;

function failureCause(error: unknown): string {
  if (!(error instanceof Error)) return 'unknown error';
  const code = (error.cause as { code?: unknown } | undefined)?.code;
  return code ? `${error.name} ${code}` : error.name;
}

export async function fetchPulse(
  token: string | null,
  path: string,
  init: { method?: string; body?: BodyInit; signal?: AbortSignal } = {},
): Promise<Response> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (init.body !== undefined) headers['Content-Type'] = 'application/json';
  const method = init.method ?? 'GET';
  const timeout = AbortSignal.timeout(UPSTREAM_TIMEOUT_MS);
  try {
    return await fetch(`${apiBaseUrl()}${path}`, {
      method,
      headers,
      body: init.body,
      cache: 'no-store',
      redirect: 'error',
      signal: init.signal ? AbortSignal.any([init.signal, timeout]) : timeout,
    });
  } catch (error) {
    if (init.signal?.aborted) throw error;
    console.error(`Pulse API unreachable: ${method} ${path.split('?', 1)[0]}: ${failureCause(error)}`);
    throw new PulseApiError(502, 'api_unreachable');
  }
}

export function pulseApiFor(token: string): PulseApi {
  return createPulseApi(async <T>(path: string, init: PulseRequestInit = {}) =>
    readPulseResponse<T>(
      await fetchPulse(token, `/v1${path}`, {
        method: init.method,
        body: init.method === 'POST' ? JSON.stringify(init.body ?? {}) : undefined,
        signal: init.signal,
      }),
    ),
  );
}

export async function pulseHealth(): Promise<Health> {
  return readPulseResponse<Health>(await fetchPulse(null, '/health'));
}
