import { BookOpen, FlaskConical, Home, MessagesSquare, type LucideIcon } from 'lucide-react';
import type { MessageKey } from '@/i18n/messages';
import { VIEW_IDS, VIEWS, type ViewId } from '@/lib/scopes';

export const VIEW_ICONS: Record<ViewId, LucideIcon> = {
  overview: Home,
  answers: MessagesSquare,
  benchmarks: FlaskConical,
  gaps: BookOpen,
};

export const VIEW_LABELS: Record<ViewId, MessageKey> = {
  overview: 'chrome.nav.overview',
  answers: 'chrome.nav.answers',
  benchmarks: 'chrome.nav.benchmarks',
  gaps: 'chrome.nav.gaps',
};

export function activeView(pathname: string): ViewId | undefined {
  return VIEW_IDS.find((id) => {
    const { href } = VIEWS[id];
    return pathname === href || (href !== '/' && pathname.startsWith(`${href}/`));
  });
}
