import type { Me } from '@/lib/pulse-types';

export const TOKEN = 'pulse_secret-token-value-0123456789';
export const SESSION_SECRET = 'test-session-secret-0123456789abcdef';

export function makeMe(overrides: Partial<Me> = {}): Me {
  return {
    tenant_id: 'demo',
    installation_id: null,
    scopes: ['analytics:read', 'answers:read', 'content:read', 'eval:run', 'quality:admin'],
    allowed_collections: ['billing', 'service'],
    installations: ['weave-demo-01'],
    eval_targets: [],
    label: 'Demo',
    expires_at: null,
    min_group_size: 5,
    ...overrides,
  };
}

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}
