import type { NextRequest, NextResponse } from 'next/server';
import { errorFromBody, PulseApiError } from '@/lib/pulse-error';
import { sessionCookieName } from '@/lib/request-origin';
import { isProxiedRoute, type ProxiedMethod } from '@/server/proxy-routes';
import { fetchPulse } from '@/server/pulse-server';
import { readLimitedBody } from '@/server/request-body';
import { rejectUntrustedMutation } from '@/server/request-guard';
import { dataJson, emptyResponse, errorJson } from '@/server/responses';
import { clearSessionCookie, openSession } from '@/server/session-cookie';

const PREFIX = '/api/pulse';
const MAX_BODY_BYTES = 8 * 1024 * 1024;

async function forward(request: NextRequest, method: ProxiedMethod): Promise<NextResponse> {
  const path = request.nextUrl.pathname.slice(PREFIX.length);
  if (!isProxiedRoute(method, path)) return errorJson(404, 'unknown_route');

  const token = openSession(request.cookies.get(sessionCookieName(request.headers))?.value);
  if (!token) return errorJson(401, 'session_expired');

  let body: BodyInit | undefined;
  if (method === 'POST') {
    const received = await readLimitedBody(request, MAX_BODY_BYTES);
    if (received === null) return errorJson(413, 'too_large');
    body = received;
  }

  let upstream: Response;
  try {
    upstream = await fetchPulse(token, `/v1${path}${request.nextUrl.search}`, { method, body, signal: request.signal });
  } catch (error) {
    if (error instanceof PulseApiError) return errorJson(error.status, error.code);
    throw error;
  }

  if (upstream.status === 204) return emptyResponse(204);
  const payload: unknown = await upstream.json().catch((error: unknown) => {
    if (request.signal.aborted) throw error;
    return undefined;
  });
  if (upstream.ok) return payload === undefined ? errorJson(502, 'unexpected') : dataJson(payload, upstream.status);

  const failure = errorFromBody(upstream.status, payload);
  const response = errorJson(failure.status, failure.code, failure.detail);
  if (upstream.status === 401) clearSessionCookie(response, request.headers);
  return response;
}

async function relay(request: NextRequest, method: ProxiedMethod): Promise<NextResponse> {
  try {
    return await forward(request, method);
  } catch (error) {
    if (request.signal.aborted) return emptyResponse(499);
    throw error;
  }
}

export async function GET(request: NextRequest): Promise<NextResponse> {
  return relay(request, 'GET');
}

export async function POST(request: NextRequest): Promise<NextResponse> {
  return rejectUntrustedMutation(request) ?? relay(request, 'POST');
}

export async function DELETE(request: NextRequest): Promise<NextResponse> {
  return rejectUntrustedMutation(request) ?? relay(request, 'DELETE');
}
