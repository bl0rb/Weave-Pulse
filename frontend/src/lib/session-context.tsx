'use client';

import { createContext, useContext, useMemo, type ReactNode } from 'react';
import type { Me, Scope } from './pulse-types';
import { canView, hasScope, type ViewId } from './scopes';

const SessionContext = createContext<Me | null>(null);

export function SessionProvider({ me, children }: { me: Me; children: ReactNode }) {
  return <SessionContext.Provider value={me}>{children}</SessionContext.Provider>;
}

export function useSession() {
  const me = useContext(SessionContext);
  if (!me) throw new Error('useSession requires a SessionProvider');
  return useMemo(
    () => ({ me, can: (scope: Scope) => hasScope(me, scope), canView: (view: ViewId) => canView(me, view) }),
    [me],
  );
}
