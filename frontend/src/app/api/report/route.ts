import type { NextRequest, NextResponse } from 'next/server';
import { PulseApiError, readPulseResponse } from '@/lib/pulse-error';
import type { RunReport } from '@/lib/pulse-types';
import { fetchPulse } from '@/server/pulse-server';
import { readLimitedBody } from '@/server/request-body';
import { rejectUntrustedMutation } from '@/server/request-guard';
import { dataJson, emptyResponse, errorJson } from '@/server/responses';

const MAX_BODY_BYTES = 1024;
const TOKEN_PATTERN = /^report_[A-Za-z0-9_-]{20,200}$/;

function submittedToken(body: Buffer): string {
  try {
    const token = (JSON.parse(body.toString('utf8')) as { token?: unknown } | null)?.token;
    return typeof token === 'string' ? token : '';
  } catch {
    return '';
  }
}

export async function POST(request: NextRequest): Promise<NextResponse> {
  const rejected = rejectUntrustedMutation(request);
  if (rejected) return rejected;
  const body = await readLimitedBody(request, MAX_BODY_BYTES);
  if (body === null) return errorJson(413, 'too_large');
  const token = submittedToken(body);
  if (!TOKEN_PATTERN.test(token)) return errorJson(404, 'report_not_found');
  try {
    const response = await fetchPulse(token, '/v1/report', { signal: request.signal });
    return dataJson(await readPulseResponse<RunReport>(response));
  } catch (error) {
    if (request.signal.aborted) return emptyResponse(499);
    if (error instanceof PulseApiError) return errorJson(error.status, error.code);
    throw error;
  }
}
