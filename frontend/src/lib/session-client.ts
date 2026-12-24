import type { Me } from './pulse-types';
import { PulseApiError, readPulseResponse } from './pulse-error';

async function sessionRequest(method: 'GET' | 'POST' | 'DELETE', body?: unknown): Promise<Me | null> {
  let response: Response;
  try {
    response = await fetch('/api/session', {
      method,
      headers: method === 'GET' ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: 'no-store',
      credentials: 'same-origin',
    });
  } catch {
    throw new PulseApiError(0, 'network_error');
  }
  return (await readPulseResponse<{ me: Me | null }>(response)).me;
}

export const currentSession = () => sessionRequest('GET');
export const signIn = (token: string) => sessionRequest('POST', { token });
export const signOut = () => sessionRequest('DELETE');
