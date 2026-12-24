type HeaderReader = Pick<Headers, 'get'>;

const LOCAL_HOST = /^(?:localhost|[a-z0-9-]+\.localhost|127\.0\.0\.1|\[::1\])(?::\d+)?$/i;

export const NONCE_HEADER = 'x-nonce';
export const SESSION_COOKIE = 'pulse_session';
export const SECURE_SESSION_COOKIE = `__Host-${SESSION_COOKIE}`;

function firstEntry(value: string | null): string {
  return (value ?? '').split(',')[0].trim();
}

export function requestProtocol(headers: HeaderReader): 'https' | 'http' {
  return firstEntry(headers.get('x-forwarded-proto')).toLowerCase() === 'https' ? 'https' : 'http';
}

export function requestHost(headers: HeaderReader): string {
  return firstEntry(headers.get('x-forwarded-host')) || (headers.get('host') ?? '').trim();
}

export function requestOrigin(headers: HeaderReader): string | null {
  try {
    return new URL(`${requestProtocol(headers)}://${requestHost(headers)}`).origin.toLowerCase();
  } catch {
    return null;
  }
}

function configuredHttps(): boolean {
  return (process.env.PULSE_UI_BASE_URL ?? '').trim().toLowerCase().startsWith('https://');
}

export function isEncryptedConnection(headers: HeaderReader): boolean {
  return configuredHttps() || requestProtocol(headers) === 'https';
}

export function requiresSecureCookie(headers: HeaderReader): boolean {
  return isEncryptedConnection(headers) || !LOCAL_HOST.test(requestHost(headers));
}

export function sessionCookieName(headers: HeaderReader): string {
  return requiresSecureCookie(headers) ? SECURE_SESSION_COOKIE : SESSION_COOKIE;
}
