// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useLocalPages } from '@/components/benchmarks/use-local-pages';
import { FilterBar } from '@/components/ui/filter-bar';
import { makeMe } from '@/test-stubs/fixtures';
import { SessionProvider } from './session-context';
import { useCursorPages } from './use-cursor-pages';
import { useFilters } from './use-filters';

const navigation = vi.hoisted(() => ({ search: '', replace: vi.fn() }));

vi.mock('next/navigation', () => ({
  usePathname: () => '/',
  useRouter: () => ({ replace: navigation.replace }),
  useSearchParams: () => new URLSearchParams(navigation.search),
}));

const wrapper = ({ children }: { children: ReactNode }) => (
  <SessionProvider me={makeMe({ installations: ['a', 'b'] })}>{children}</SessionProvider>
);
const requested = () => new URL(navigation.replace.mock.lastCall?.[0] ?? '/', 'http://localhost').searchParams;

beforeEach(() => {
  navigation.search = '';
  navigation.replace.mockReset();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe('useFilters', () => {
  function Filters() {
    const { filters, setFilters, setParam, resetFilters } = useFilters();
    return (
      <>
        <FilterBar filters={filters} onChange={setFilters} onReset={resetFilters} />
        <button type="button" onClick={() => setParam('granularity', 'week')}>
          Woche
        </button>
      </>
    );
  }
  const enter = (label: string, value: string) => {
    const input = screen.getByLabelText(label);
    fireEvent.change(input, { target: { value } });
    fireEvent.blur(input);
  };

  it('keeps every change made before the address is updated', () => {
    render(<Filters />, { wrapper });
    enter('Metadatum', 'document_type');
    fireEvent.change(screen.getByLabelText('Zeitraum'), { target: { value: 'last-month' } });
    fireEvent.click(screen.getByRole('button', { name: 'Woche' }));
    expect(Object.fromEntries(requested())).toEqual({
      meta: 'document_type',
      range: 'last-month',
      granularity: 'week',
    });
  });

  it('keeps both ends of a custom range that are changed in quick succession', () => {
    navigation.search = 'range=custom&from=2026-10-01&to=2026-10-15';
    render(<Filters />, { wrapper });
    enter('Von', '2026-10-05');
    enter('Bis', '2026-10-20');
    expect(Object.fromEntries(requested())).toEqual({ range: 'custom', from: '2026-10-05', to: '2026-10-20' });
    enter('Von', '2026-11-01');
    expect(Object.fromEntries(requested())).toEqual({ range: 'custom', from: '2026-11-01', to: '2026-11-01' });
  });

  it('starts from the address again once it changed', () => {
    const { rerender } = render(<Filters />, { wrapper });
    enter('Metadatum', 'document_type');
    navigation.search = 'bot=service';
    rerender(<Filters />);
    navigation.search = '';
    rerender(<Filters />);
    fireEvent.click(screen.getByRole('button', { name: 'Woche' }));
    expect(Object.fromEntries(requested())).toEqual({ granularity: 'week' });
  });

  it('moves to the current UTC day when the page becomes visible or a filter changes', () => {
    vi.useFakeTimers({ now: new Date('2026-12-22T20:00:00Z'), toFake: ['Date'] });
    const { result } = renderHook(() => useFilters(), { wrapper });
    const { query } = result.current;
    expect(query.to).toBe('2026-12-23T00:00:00Z');
    act(() => void document.dispatchEvent(new Event('visibilitychange')));
    expect(result.current.query).toBe(query);
    vi.setSystemTime(new Date('2026-12-23T09:00:00Z'));
    act(() => void document.dispatchEvent(new Event('visibilitychange')));
    expect(result.current.query.to).toBe('2026-12-24T00:00:00Z');
    vi.setSystemTime(new Date('2026-12-24T09:00:00Z'));
    act(() => result.current.setFilters({ botId: 'service' }));
    expect(result.current.query.to).toBe('2026-12-25T00:00:00Z');
  });
});

describe('paging', () => {
  it('starts at the first page when an earlier list is shown again', async () => {
    const load = vi.fn(async (cursor: string | undefined) => ({ items: [cursor], next_cursor: 'c1' }));
    const { result, rerender } = renderHook(({ key }) => useCursorPages(key, load), { initialProps: { key: 'a' } });
    await waitFor(() => expect(result.current.hasNext).toBe(true));
    act(() => result.current.next());
    expect(result.current.page).toBe(2);
    rerender({ key: 'b' });
    expect(result.current.page).toBe(1);
    rerender({ key: 'a' });
    expect(result.current.page).toBe(1);
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(load.mock.lastCall?.[0]).toBeUndefined();
  });

  it('starts at the first local page when an earlier list is shown again', () => {
    const rows = Array.from({ length: 120 }, (_, index) => index);
    const { result, rerender } = renderHook(({ key }) => useLocalPages(rows, key), { initialProps: { key: 'a' } });
    act(() => result.current.next());
    expect(result.current.page).toBe(2);
    rerender({ key: 'b' });
    expect(result.current.page).toBe(1);
    rerender({ key: 'a' });
    expect(result.current.page).toBe(1);
    expect(result.current.rows[0]).toBe(0);
  });
});
