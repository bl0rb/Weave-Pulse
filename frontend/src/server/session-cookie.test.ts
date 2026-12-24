import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { SESSION_SECRET, TOKEN } from '@/test-stubs/fixtures';
import { SESSION_MAX_AGE_SECONDS, openSession, sealSession, sessionLifetimeSeconds } from './session-cookie';

const NOW = Date.parse('2026-12-22T12:00:00Z');

beforeEach(() => vi.stubEnv('PULSE_UI_SESSION_SECRET', SESSION_SECRET));
afterEach(() => vi.unstubAllEnvs());

it('round-trips a token without exposing it in the cookie value', () => {
  const sealed = sealSession(TOKEN, NOW + 1000);
  expect(openSession(sealed, NOW)).toBe(TOKEN);
  expect(sealed).not.toContain(TOKEN);
  expect(Buffer.from(sealed, 'base64url').toString('latin1')).not.toContain(TOKEN);
  expect(sealSession(TOKEN, NOW + 1000)).not.toBe(sealed);
});

it('rejects expired, tampered and foreign values', () => {
  const sealed = sealSession(TOKEN, NOW + 1000);
  expect(openSession(sealed, NOW + 1000)).toBeNull();
  const raw = Buffer.from(sealed, 'base64url');
  raw[raw.length - 1] ^= 1;
  expect(openSession(raw.toString('base64url'), NOW)).toBeNull();
  for (const value of [undefined, '', 'x', TOKEN]) expect(openSession(value, NOW)).toBeNull();
  vi.stubEnv('PULSE_UI_SESSION_SECRET', `${SESSION_SECRET}-rotated`);
  expect(openSession(sealed, NOW)).toBeNull();
});

it('never outlives the token', () => {
  expect(sessionLifetimeSeconds(null, NOW)).toBe(SESSION_MAX_AGE_SECONDS);
  expect(sessionLifetimeSeconds('2026-12-22T13:00:00Z', NOW)).toBe(3600);
  expect(sessionLifetimeSeconds('2030-01-01T00:00:00Z', NOW)).toBe(SESSION_MAX_AGE_SECONDS);
  expect(sessionLifetimeSeconds('2026-12-22T11:00:00Z', NOW)).toBe(0);
  expect(sessionLifetimeSeconds('invalid', NOW)).toBe(0);
});

it('requires a strong secret in production and allows an ephemeral one in development', () => {
  vi.stubEnv('PULSE_UI_SESSION_SECRET', '');
  expect(openSession(sealSession(TOKEN, NOW + 1000), NOW)).toBe(TOKEN);
  vi.stubEnv('NODE_ENV', 'production');
  expect(() => sealSession(TOKEN, NOW)).toThrow('required');
  vi.stubEnv('PULSE_UI_SESSION_SECRET', 'short');
  expect(() => sealSession(TOKEN, NOW)).toThrow('shorter');
  vi.stubEnv('PULSE_UI_SESSION_SECRET', 'a'.repeat(40));
  expect(() => sealSession(TOKEN, NOW)).toThrow('distinct');
});
