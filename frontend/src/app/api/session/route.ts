import type { NextRequest, NextResponse } from 'next/server';
import { PulseApiError } from '@/lib/pulse-error';
import type { Me } from '@/lib/pulse-types';
import { isEncryptedConnection, requiresSecureCookie, sessionCookieName } from '@/lib/request-origin';
import { landingPath } from '@/lib/scopes';
import { sessionSecretProblem } from '@/server/config';
import { pulseApiFor } from '@/server/pulse-server';
import { readLimitedBody } from '@/server/request-body';
import { rejectUntrustedMutation } from '@/server/request-guard';
import { dataJson, errorJson } from '@/server/responses';
import { clearSessionCookie, openSession, sessionLifetimeSeconds, setSessionCookie } from '@/server/session-cookie';

const MAX_BODY_BYTES = 4096;
const TOKEN_PATTERN = /^[\x21-\x7e]{1,500}$/;

function submittedToken(body: Buffer): string {
  try {
    const token = (JSON.parse(body.toString('utf8')) as { token?: unknown } | null)?.token;
    return typeof token === 'string' ? token.trim() : '';
  } catch {
    return '';
  }
}

function upstreamFailure(error: unknown): NextResponse {
  if (error instanceof PulseApiError) return errorJson(error.status, error.code);
  throw error;
}

export async function GET(request: NextRequest): Promise<NextResponse> {
  const token = openSession(request.cookies.get(sessionCookieName(request.headers))?.value);
  if (!token) return dataJson({ me: null });
  try {
    return dataJson({ me: await pulseApiFor(token).me() });
  } catch (error) {
    if (!(error instanceof PulseApiError) || error.status !== 401) return upstreamFailure(error);
    const response = dataJson({ me: null });
    clearSessionCookie(response, request.headers);
    return response;
  }
}

export async function POST(request: NextRequest): Promise<NextResponse> {
  const rejected = rejectUntrustedMutation(request);
  if (rejected) return rejected;
  if (sessionSecretProblem()) return errorJson(500, 'session_not_configured');
  if (requiresSecureCookie(request.headers) && !isEncryptedConnection(request.headers)) {
    return errorJson(400, 'insecure_connection');
  }

  const body = await readLimitedBody(request, MAX_BODY_BYTES);
  if (body === null) return errorJson(413, 'too_large');
  const token = submittedToken(body);
  if (!TOKEN_PATTERN.test(token)) return errorJson(400, 'invalid_token');

  let me: Me;
  try {
    me = await pulseApiFor(token).me();
  } catch (error) {
    if (error instanceof PulseApiError && error.status === 401) return errorJson(401, 'invalid_token');
    return upstreamFailure(error);
  }
  if (!landingPath(me)) return errorJson(403, 'no_view_scope');

  const response = dataJson({ me });
  setSessionCookie(response, request.headers, token, sessionLifetimeSeconds(me.expires_at));
  return response;
}

export async function DELETE(request: NextRequest): Promise<NextResponse> {
  const rejected = rejectUntrustedMutation(request);
  if (rejected) return rejected;
  const response = dataJson({ me: null });
  clearSessionCookie(response, request.headers);
  return response;
}
