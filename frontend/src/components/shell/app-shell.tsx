'use client';

import { Suspense, useCallback, useState, type ReactNode } from 'react';
import { useNavigationRecorder } from '@/lib/navigation-history';
import type { Me } from '@/lib/pulse-types';
import { SessionProvider } from '@/lib/session-context';
import { SidebarNav } from './sidebar-nav';
import { Topbar } from './topbar';

function NavigationRecorder() {
  useNavigationRecorder();
  return null;
}

export function AppShell({ me, children }: { me: Me; children: ReactNode }) {
  const [navOpen, setNavOpen] = useState(false);
  const openNav = useCallback(() => setNavOpen(true), []);
  return (
    <SessionProvider me={me}>
      <Suspense>
        <NavigationRecorder />
      </Suspense>
      <SidebarNav open={navOpen} onOpenChange={setNavOpen} />
      <div className="lg:pl-64">
        <Topbar onMenuClick={openNav} />
        {children}
      </div>
    </SessionProvider>
  );
}
