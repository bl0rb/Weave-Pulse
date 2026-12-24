import 'server-only';

const MIN_SECRET_LENGTH = 32;
const MIN_SECRET_DISTINCT_CHARS = 8;
const DEFAULT_API_BASE_URL = 'http://localhost:8090';

export class SessionSecretError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'SessionSecretError';
  }
}

export function apiBaseUrl(): string {
  return (process.env.PULSE_API_BASE_URL?.trim() || DEFAULT_API_BASE_URL).replace(/\/+$/, '');
}

export function publicOrigin(): string | null {
  const configured = process.env.PULSE_UI_BASE_URL?.trim();
  if (!configured) return null;
  try {
    return new URL(configured).origin.toLowerCase();
  } catch {
    return null;
  }
}

export function publicUrlProblem(): string | null {
  const configured = process.env.PULSE_UI_BASE_URL?.trim();
  if (!configured || (/^https?:\/\//i.test(configured) && URL.canParse(configured))) return null;
  return 'PULSE_UI_BASE_URL must be a complete address starting with http:// or https://';
}

export function sessionSecretProblem(): string | null {
  const secret = process.env.PULSE_UI_SESSION_SECRET?.trim() ?? '';
  if (!secret) return process.env.NODE_ENV === 'production' ? 'PULSE_UI_SESSION_SECRET is required' : null;
  if (secret.length < MIN_SECRET_LENGTH) {
    return `PULSE_UI_SESSION_SECRET is shorter than ${MIN_SECRET_LENGTH} characters`;
  }
  if (new Set(secret).size < MIN_SECRET_DISTINCT_CHARS) {
    return `PULSE_UI_SESSION_SECRET has fewer than ${MIN_SECRET_DISTINCT_CHARS} distinct characters`;
  }
  return null;
}

export function configuredSessionSecret(): string | null {
  const problem = sessionSecretProblem();
  if (problem) throw new SessionSecretError(problem);
  return process.env.PULSE_UI_SESSION_SECRET?.trim() || null;
}
