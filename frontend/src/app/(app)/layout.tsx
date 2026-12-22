import type { ReactNode } from 'react';
import { redirect } from 'next/navigation';
import { AppShell } from '@/components/shell/app-shell';
import { ServiceUnavailable } from '@/components/shell/service-unavailable';
import { loadSession } from '@/server/session';

export default async function AppLayout({ children }: { children: ReactNode }) {
  const session = await loadSession();
  if (session.status === 'anonymous') redirect('/login');
  if (session.status === 'expired') redirect('/login?reason=expired');
  if (session.status === 'unavailable') return <ServiceUnavailable />;
  return <AppShell me={session.me}>{children}</AppShell>;
}
