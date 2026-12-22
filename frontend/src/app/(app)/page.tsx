import type { Metadata } from 'next';
import { redirect } from 'next/navigation';
import { OverviewView } from '@/components/overview/overview-view';
import { ViewGate } from '@/components/shell/view-gate';
import { getTranslator } from '@/i18n/server';
import { canView, landingPath } from '@/lib/scopes';
import { loadSession } from '@/server/session';

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getTranslator();
  return { title: t('overview.title') };
}

export default async function OverviewPage() {
  const session = await loadSession();
  if (session.status === 'active' && !canView(session.me, 'overview')) {
    const landing = landingPath(session.me);
    if (landing) redirect(landing);
  }
  return (
    <ViewGate view="overview">
      <OverviewView />
    </ViewGate>
  );
}
