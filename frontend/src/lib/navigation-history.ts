'use client';

import { useEffect } from 'react';
import { usePathname, useSearchParams } from 'next/navigation';

const DEPTH_KEY = '__weavePulseDepth';
const listeners = new Set<() => void>();
let installed = false;

function depthOf(state: unknown): number {
  const value = state && typeof state === 'object' ? (state as Record<string, unknown>)[DEPTH_KEY] : undefined;
  return typeof value === 'number' ? value : 0;
}

function withDepth(state: unknown, depth: number): object {
  return { ...(state && typeof state === 'object' ? state : {}), [DEPTH_KEY]: depth };
}

function install(): void {
  if (installed || typeof window === 'undefined') return;
  installed = true;
  const { history } = window;
  const push = history.pushState.bind(history);
  const replace = history.replaceState.bind(history);
  history.pushState = (state, unused, url) => push(withDepth(state, depthOf(history.state) + 1), unused, url);
  history.replaceState = (state, unused, url) => replace(withDepth(state, depthOf(history.state)), unused, url);
}

export function canGoBackInApp(): boolean {
  return typeof window !== 'undefined' && depthOf(window.history.state) > 0;
}

export function subscribeNavigation(listener: () => void): () => void {
  install();
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useNavigationRecorder(): void {
  const pathname = usePathname();
  const search = useSearchParams().toString();
  useEffect(() => {
    install();
    listeners.forEach((listener) => listener());
  }, [pathname, search]);
}
