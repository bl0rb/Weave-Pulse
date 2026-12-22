import 'server-only';
import type { NextRequest, NextResponse } from 'next/server';
import { requestOrigin } from '@/lib/request-origin';
import { publicOrigin } from './config';
import { errorJson } from './responses';

export function rejectUntrustedMutation(request: NextRequest): NextResponse | null {
  const origin = request.headers.get('origin');
  const trusted =
    origin !== null
      ? [publicOrigin(), requestOrigin(request.headers)].includes(origin.toLowerCase())
      : request.headers.get('sec-fetch-site') === 'same-origin';
  if (!trusted) return errorJson(403, 'cross_site_request');

  const mediaType = (request.headers.get('content-type') ?? '').split(';', 1)[0].trim().toLowerCase();
  return mediaType === 'application/json' ? null : errorJson(415, 'json_required');
}
