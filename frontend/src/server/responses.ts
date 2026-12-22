import 'server-only';
import { NextResponse } from 'next/server';

const NO_STORE = { 'Cache-Control': 'no-store' };

export function dataJson(body: unknown, status = 200): NextResponse {
  return NextResponse.json(body, { status, headers: NO_STORE });
}

export function emptyResponse(status: 204 | 499): NextResponse {
  return new NextResponse(null, { status, headers: NO_STORE });
}

export function errorJson(status: number, code: string, detail: string | null = null): NextResponse {
  return dataJson({ code, detail }, status);
}
