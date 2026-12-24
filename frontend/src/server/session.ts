import 'server-only';
import { cache } from 'react';
import { cookies, headers } from 'next/headers';
import { redirect } from 'next/navigation';
import type { PulseApi } from '@/lib/pulse-api';
import { PulseApiError } from '@/lib/pulse-error';
import type { Me } from '@/lib/pulse-types';
import { sessionCookieName } from '@/lib/request-origin';
import { pulseApiFor } from './pulse-server';
import { openSession } from './session-cookie';

export type SessionState =
  | { status: 'anonymous' }
  | { status: 'expired' }
  | { status: 'unavailable' }
  | { status: 'active'; me: Me };

const sessionToken = cache(async (): Promise<string | null> => {
  const [cookieStore, headerStore] = await Promise.all([cookies(), headers()]);
  return openSession(cookieStore.get(sessionCookieName(headerStore))?.value);
});

export const loadSession = cache(async (): Promise<SessionState> => {
  const token = await sessionToken();
  if (!token) return { status: 'anonymous' };
  try {
    return { status: 'active', me: await pulseApiFor(token).me() };
  } catch (error) {
    if (error instanceof PulseApiError) return { status: error.status === 401 ? 'expired' : 'unavailable' };
    throw error;
  }
});

export async function serverPulse(): Promise<PulseApi> {
  const token = await sessionToken();
  if (!token) redirect('/login');
  return pulseApiFor(token);
}
