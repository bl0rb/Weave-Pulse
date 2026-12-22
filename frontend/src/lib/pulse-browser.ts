import { createPulseApi, type PulseRequestInit } from './pulse-api';
import { PulseApiError, readPulseResponse } from './pulse-error';

export function loginUrl(reason?: 'expired'): string {
  const params = new URLSearchParams();
  if (reason) params.set('reason', reason);
  params.set('returnTo', `${window.location.pathname}${window.location.search}`);
  return `/login?${params.toString()}`;
}

async function browserRequest<T>(path: string, init: PulseRequestInit = {}): Promise<T> {
  const mutation = init.method === 'POST';
  let response: Response;
  try {
    response = await fetch(`/api/pulse${path}`, {
      method: init.method ?? 'GET',
      headers: mutation ? { 'Content-Type': 'application/json' } : undefined,
      body: mutation ? JSON.stringify(init.body ?? {}) : undefined,
      signal: init.signal,
      cache: 'no-store',
      credentials: 'same-origin',
    });
  } catch (error) {
    if (init.signal?.aborted) throw error;
    throw new PulseApiError(0, 'network_error');
  }
  if (response.status === 401) window.location.assign(loginUrl('expired'));
  return readPulseResponse<T>(response);
}

export const pulse = createPulseApi(browserRequest);
