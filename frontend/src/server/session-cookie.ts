import 'server-only';
import { createCipheriv, createDecipheriv, hkdfSync, randomBytes } from 'node:crypto';
import type { NextResponse } from 'next/server';
import { requiresSecureCookie, sessionCookieName } from '@/lib/request-origin';
import { configuredSessionSecret } from './config';

export const SESSION_MAX_AGE_SECONDS = 12 * 60 * 60;

const ALGORITHM = 'aes-256-gcm';
const KEY_CONTEXT = 'pulse-ui-session-v1';
const IV_BYTES = 12;
const TAG_BYTES = 16;

const processState = globalThis as typeof globalThis & { __pulseDevSessionSecret?: string };

function sessionKey(): Buffer {
  const secret =
    configuredSessionSecret() ?? (processState.__pulseDevSessionSecret ??= randomBytes(32).toString('base64url'));
  return Buffer.from(hkdfSync('sha256', secret, '', KEY_CONTEXT, 32));
}

export function sessionLifetimeSeconds(tokenExpiresAt: string | null, now: number = Date.now()): number {
  if (!tokenExpiresAt) return SESSION_MAX_AGE_SECONDS;
  const remaining = Math.floor((Date.parse(tokenExpiresAt) - now) / 1000);
  return Math.max(0, Math.min(SESSION_MAX_AGE_SECONDS, Number.isNaN(remaining) ? 0 : remaining));
}

export function sealSession(token: string, expiresAt: number): string {
  const iv = randomBytes(IV_BYTES);
  const cipher = createCipheriv(ALGORITHM, sessionKey(), iv, { authTagLength: TAG_BYTES });
  cipher.setAAD(Buffer.from(KEY_CONTEXT));
  const sealed = Buffer.concat([cipher.update(JSON.stringify({ token, expiresAt }), 'utf8'), cipher.final()]);
  return Buffer.concat([iv, cipher.getAuthTag(), sealed]).toString('base64url');
}

export function openSession(value: string | null | undefined, now: number = Date.now()): string | null {
  if (!value) return null;
  const key = sessionKey();
  const raw = Buffer.from(value, 'base64url');
  if (raw.length <= IV_BYTES + TAG_BYTES) return null;
  try {
    const decipher = createDecipheriv(ALGORITHM, key, raw.subarray(0, IV_BYTES), { authTagLength: TAG_BYTES });
    decipher.setAAD(Buffer.from(KEY_CONTEXT));
    decipher.setAuthTag(raw.subarray(IV_BYTES, IV_BYTES + TAG_BYTES));
    const plain = Buffer.concat([decipher.update(raw.subarray(IV_BYTES + TAG_BYTES)), decipher.final()]);
    const { token, expiresAt } = JSON.parse(plain.toString('utf8')) as { token?: unknown; expiresAt?: unknown };
    if (typeof token !== 'string' || typeof expiresAt !== 'number' || expiresAt <= now) return null;
    return token;
  } catch {
    return null;
  }
}

function cookieAttributes(headers: Headers) {
  return {
    name: sessionCookieName(headers),
    httpOnly: true,
    secure: requiresSecureCookie(headers),
    sameSite: 'strict' as const,
    path: '/',
  };
}

export function setSessionCookie(response: NextResponse, headers: Headers, token: string, lifetimeSeconds: number): void {
  response.cookies.set({
    ...cookieAttributes(headers),
    value: sealSession(token, Date.now() + lifetimeSeconds * 1000),
    maxAge: lifetimeSeconds,
  });
}

export function clearSessionCookie(response: NextResponse, headers: Headers): void {
  response.cookies.set({ ...cookieAttributes(headers), value: '', maxAge: 0 });
}
