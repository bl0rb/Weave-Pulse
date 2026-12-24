const STATUS_CODES: Record<number, string> = {
  400: 'bad_request',
  401: 'session_expired',
  403: 'scope_required',
  404: 'not_found',
  413: 'too_large',
  422: 'validation_error',
  502: 'api_unreachable',
  503: 'unavailable',
};

export class PulseApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly detail: string | null;

  constructor(status: number, code: string, detail: string | null = null) {
    super(`${code} (${status})`);
    this.name = 'PulseApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

function validationDetail(detail: unknown): string | null {
  if (!Array.isArray(detail)) return null;
  const messages = detail.flatMap((entry) => {
    if (typeof entry !== 'object' || entry === null) return [];
    const { loc, msg } = entry as { loc?: unknown; msg?: unknown };
    if (typeof msg !== 'string') return [];
    const field = Array.isArray(loc) ? loc.filter((part) => part !== 'body' && part !== 'query').join('.') : '';
    return [field ? `${field}: ${msg}` : msg];
  });
  return messages.length > 0 ? messages.join('; ') : null;
}

export function errorFromBody(status: number, body: unknown): PulseApiError {
  const { code, detail } = (typeof body === 'object' && body !== null ? body : {}) as { code?: unknown; detail?: unknown };
  return new PulseApiError(
    status,
    typeof code === 'string' && code ? code : (STATUS_CODES[status] ?? 'unexpected'),
    typeof detail === 'string' ? detail : validationDetail(detail),
  );
}

export async function readPulseResponse<T>(response: Response): Promise<T> {
  if (response.status === 204) return undefined as T;
  const body: unknown = await response.json().catch(() => undefined);
  if (!response.ok) throw errorFromBody(response.status, body);
  if (body === undefined) throw new PulseApiError(response.status, 'unexpected');
  return body as T;
}
