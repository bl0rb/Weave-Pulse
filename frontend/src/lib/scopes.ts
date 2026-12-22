import type { Me, Scope } from './pulse-types';

export type ViewId = 'overview' | 'answers' | 'benchmarks' | 'gaps';

export const VIEWS: Record<ViewId, { href: string; anyOf: readonly Scope[] }> = {
  overview: { href: '/', anyOf: ['analytics:read'] },
  answers: { href: '/antworten', anyOf: ['answers:read'] },
  benchmarks: { href: '/benchmarks', anyOf: ['eval:run', 'quality:admin'] },
  gaps: { href: '/wissensluecken', anyOf: ['answers:read'] },
};

export const VIEW_IDS = Object.keys(VIEWS) as ViewId[];

export function hasScope(me: Pick<Me, 'scopes'>, scope: Scope): boolean {
  return me.scopes.includes(scope);
}

export function canView(me: Pick<Me, 'scopes'>, view: ViewId): boolean {
  return VIEWS[view].anyOf.some((scope) => hasScope(me, scope));
}

export function landingPath(me: Pick<Me, 'scopes'>): string | null {
  const view = VIEW_IDS.find((id) => canView(me, id));
  return view ? VIEWS[view].href : null;
}
