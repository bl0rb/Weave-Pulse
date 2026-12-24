// @vitest-environment jsdom
import { act, cleanup, createEvent, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useNavigationRecorder } from '@/lib/navigation-history';
import { BackLink } from './back-link';

const navigation = vi.hoisted(() => ({ back: vi.fn(), pathname: '/antworten/a' }));

vi.mock('next/navigation', () => ({
  usePathname: () => navigation.pathname,
  useRouter: () => ({ back: navigation.back }),
  useSearchParams: () => new URLSearchParams(),
}));

function Shell() {
  useNavigationRecorder();
  return <BackLink fallbackHref="/antworten" fallbackLabel="Zurück zu den Antworten" />;
}

beforeEach(() => {
  navigation.back.mockReset();
  navigation.pathname = '/antworten/a';
});
afterEach(cleanup);

const click = (link: HTMLElement, options = {}) => {
  const event = createEvent.click(link, options);
  document.addEventListener('click', (last) => last.preventDefault(), { once: true });
  fireEvent(link, event);
};

it('links to the parent page on a direct visit and goes back after navigating in the app', () => {
  const { rerender } = render(<Shell />);
  const link = screen.getByRole('link', { name: 'Zurück zu den Antworten' });
  expect(link.getAttribute('href')).toBe('/antworten');

  act(() => {
    window.history.replaceState({ page: 1 }, '', '/wissensluecken?gap=clarify');
    window.history.pushState({ page: 2 }, '', '/antworten/b');
    navigation.pathname = '/antworten/b';
    rerender(<Shell />);
  });
  expect(window.history.state).toMatchObject({ page: 2 });
  const back = screen.getByRole('link', { name: 'Zurück' });
  click(back, { metaKey: true });
  expect(navigation.back).not.toHaveBeenCalled();
  click(back);
  expect(navigation.back).toHaveBeenCalledTimes(1);
});
