import { NextRequest } from 'next/server';
import { afterEach, expect, it, vi } from 'vitest';
import { proxy } from './proxy';

function visit(url: string, headers: Record<string, string> = {}) {
  return proxy(new NextRequest(url, { headers: { host: new URL(url).host, ...headers } }));
}

afterEach(() => vi.unstubAllEnvs());

it('sends visitors without a session to the login page and keeps their destination', () => {
  expect(visit('http://localhost:3090/').headers.get('location')).toBe('http://localhost:3090/login');
  expect(visit('http://localhost:3090/antworten?bot=a').headers.get('location')).toBe(
    'http://localhost:3090/login?returnTo=%2Fantworten%3Fbot%3Da',
  );
});

it('lets signed-in visitors, the login page and the API routes through', () => {
  const pass = (response: Response) => expect(response.headers.get('location')).toBeNull();
  pass(visit('http://localhost:3090/antworten', { cookie: 'pulse_session=x' }));
  pass(visit('http://localhost:3090/login'));
  pass(visit('http://localhost:3090/report'));
  pass(visit('http://localhost:3090/api/session'));
  expect(visit('http://localhost:3090/report/x').headers.get('location')).toContain('/login');
  expect(visit('https://pulse.example/', { cookie: 'pulse_session=x', 'x-forwarded-proto': 'https' }).status).toBe(307);
  pass(visit('https://pulse.example/', { cookie: '__Host-pulse_session=x', 'x-forwarded-proto': 'https' }));
});

it('hands a fresh nonce to the page and ignores one sent by the client', () => {
  const nonces = [1, 2].map(() => {
    const response = visit('http://localhost:3090/login', { 'x-nonce': 'client-value' });
    const nonce = response.headers.get('x-middleware-request-x-nonce');
    expect(response.headers.get('content-security-policy')).toContain(`'nonce-${nonce}'`);
    return nonce;
  });
  expect(new Set([...nonces, 'client-value']).size).toBe(3);
});

it('sets the security headers on every response', () => {
  for (const response of [visit('http://localhost:3090/login'), visit('http://localhost:3090/')]) {
    const policy = response.headers.get('content-security-policy') ?? '';
    expect(policy).toContain("connect-src 'self'");
    expect(policy).toContain("frame-ancestors 'none'");
    expect(policy).not.toContain('unsafe-eval');
    expect(policy).toMatch(/script-src 'self' 'nonce-[A-Za-z0-9+/=]{40,}';/);
    expect(response.headers.get('x-frame-options')).toBe('DENY');
    expect(response.headers.get('x-content-type-options')).toBe('nosniff');
    expect(response.headers.get('referrer-policy')).toBe('same-origin');
    expect(response.headers.get('strict-transport-security')).toBeNull();
  }
  expect(visit('https://pulse.example/login', { 'x-forwarded-proto': 'https' }).headers.get('strict-transport-security')).toContain('max-age');
});
