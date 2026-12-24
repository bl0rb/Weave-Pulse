'use client';

import type { ReactNode } from 'react';
import { Lock } from 'lucide-react';
import { Page, Panel } from '@/components/ui/page';
import { EmptyState } from '@/components/ui/states';
import { useI18n } from '@/i18n/provider';
import type { Scope } from '@/lib/pulse-types';
import { VIEWS, type ViewId } from '@/lib/scopes';
import { useSession } from '@/lib/session-context';
import { VIEW_LABELS } from './navigation';

export function ViewGate({ view, children }: { view: ViewId; children: ReactNode }) {
  const { t } = useI18n();
  const { canView } = useSession();
  if (canView(view)) return <>{children}</>;
  return (
    <Page title={t(VIEW_LABELS[view])}>
      <Panel>
        <EmptyState icon={Lock} title={t('chrome.gate.title')}>
          {t('chrome.gate.text', { scopes: VIEWS[view].anyOf.join(', ') })}
        </EmptyState>
      </Panel>
    </Page>
  );
}

export function ScopeGate({
  scope,
  fallback = null,
  children,
}: {
  scope: Scope;
  fallback?: ReactNode;
  children: ReactNode;
}) {
  const { can } = useSession();
  return <>{can(scope) ? children : fallback}</>;
}
