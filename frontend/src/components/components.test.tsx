// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Filters } from '@/lib/filters';
import type { CursorPage, Me } from '@/lib/pulse-types';
import { PulseApiError } from '@/lib/pulse-error';
import { SessionProvider } from '@/lib/session-context';
import { useCursorPages } from '@/lib/use-cursor-pages';
import { TOKEN, jsonResponse, makeMe } from '@/test-stubs/fixtures';
import { LoginForm } from './login-form';
import { SidebarNav } from './shell/sidebar-nav';
import { ScopeGate, ViewGate } from './shell/view-gate';
import { StateBadge } from './ui/badge';
import { BarList, TimeSeriesChart } from './ui/chart';
import { PagedTable } from './ui/data-table';
import { Dialog } from './ui/dialog';
import { FilterBar } from './ui/filter-bar';
import { KpiCard } from './ui/kpi-card';
import { Term } from './ui/term';

vi.mock('next/navigation', () => ({
  usePathname: () => '/antworten/abc',
  useRouter: () => ({ refresh: vi.fn(), replace: vi.fn() }),
}));

const withSession = (ui: ReactNode, me: Partial<Me> = {}) =>
  render(<SessionProvider me={makeMe(me)}>{ui}</SessionProvider>);

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('scope gating', () => {
  const nav = (me: Partial<Me>) => {
    withSession(<SidebarNav open onOpenChange={() => {}} />, me);
    return within(screen.getByRole('navigation')).queryAllByRole('link').map((link) => link.textContent);
  };

  it('shows only the views the token may open', () => {
    expect(nav({})).toEqual(['Übersicht', 'Antworten', 'Benchmarks', 'Wissenslücken']);
    expect(screen.getByRole('link', { name: 'Antworten' }).getAttribute('aria-current')).toBe('page');
    cleanup();
    expect(nav({ scopes: ['analytics:read'] })).toEqual(['Übersicht']);
    cleanup();
    expect(nav({ scopes: ['eval:run'] })).toEqual(['Benchmarks']);
  });

  it('replaces a view and hides actions without the required scope', () => {
    const ui = (
      <ViewGate view="answers">
        <p>secret list</p>
        <ScopeGate scope="content:read">
          <button type="button">content</button>
        </ScopeGate>
      </ViewGate>
    );
    withSession(ui, { scopes: ['analytics:read'] });
    expect(screen.queryByText('secret list')).toBeNull();
    expect(screen.getByText('Kein Zugriff')).toBeTruthy();
    cleanup();
    withSession(ui, { scopes: ['answers:read'] });
    expect(screen.getByText('secret list')).toBeTruthy();
    expect(screen.queryByRole('button')).toBeNull();
  });
});

describe('KpiCard', () => {
  it('distinguishes values, missing data and suppressed cells', () => {
    withSession(
      <>
        <KpiCard label="Quote" value="50 %" n={1200} />
        <KpiCard label="Leer" value={null} n={0} />
        <KpiCard label="Klein" value={null} n={null} suppressed />
      </>,
      { min_group_size: 7 },
    );
    expect(screen.getByText('n = 1.200')).toBeTruthy();
    expect(screen.getByText('Keine Daten im Zeitraum')).toBeTruthy();
    expect(screen.getByText('Ausgeblendet')).toBeTruthy();
    expect(screen.getByText('Schutz kleiner Gruppen (unter 7)')).toBeTruthy();
  });
});

describe('Term', () => {
  it('shows its description on hover and focus and closes it with Escape', () => {
    const opened = vi.fn();
    const closed = vi.fn();
    Object.assign(HTMLElement.prototype, { showPopover: opened, hidePopover: closed });
    render(<Term hint="Erster Treffer passt">Hit@1</Term>);
    const term = screen.getByRole('button', { name: 'Hit@1' });
    expect(document.getElementById(term.getAttribute('aria-describedby') ?? '')?.textContent).toBe('Erster Treffer passt');
    fireEvent.pointerEnter(term, { pointerType: 'mouse' });
    expect(opened).toHaveBeenCalledTimes(1);
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(closed).toHaveBeenCalledTimes(1);
    fireEvent.focus(term);
    expect(opened).toHaveBeenCalledTimes(2);
    fireEvent.blur(term);
    expect(closed).toHaveBeenCalledTimes(2);

    fireEvent.click(term);
    fireEvent.pointerDown(term);
    expect(closed).toHaveBeenCalledTimes(2);
    fireEvent.pointerDown(document.body);
    expect(closed).toHaveBeenCalledTimes(3);

    act(() => term.focus());
    fireEvent.scroll(window);
    expect(closed).toHaveBeenCalledTimes(3);
    act(() => term.blur());
    fireEvent.pointerEnter(term, { pointerType: 'mouse' });
    fireEvent.scroll(window);
    expect(closed).toHaveBeenCalledTimes(5);
    Reflect.deleteProperty(HTMLElement.prototype, 'showPopover');
    Reflect.deleteProperty(HTMLElement.prototype, 'hidePopover');
  });
});

describe('StateBadge', () => {
  it('translates known values and shows unknown ones verbatim', () => {
    const { container } = render(
      <>
        <StateBadge kind="outcome" value="no_context" />
        <StateBadge kind="runResult" value="regression" />
        <StateBadge kind="rating" value="constructor" />
        <StateBadge kind="rating" value={null} />
      </>,
    );
    expect(screen.getByText('Kein Wissen gefunden').className).toContain('portal-badge-warning');
    expect(screen.getByText('Verschlechtert').className).toContain('portal-badge-error');
    expect(screen.getByText('constructor').className).toContain('portal-badge-neutral');
    expect(container.textContent).toContain('–');
  });
});

describe('charts', () => {
  const points = [
    { start: '2026-12-01T00:00:00Z', values: { rate: 0.5 } },
    { start: '2026-12-02T00:00:00Z', values: { rate: 0.7 } },
    { start: '2026-12-03T00:00:00Z', values: { rate: null }, suppressed: ['rate'] },
    { start: '2026-12-04T00:00:00Z', values: { rate: 0.6 } },
  ];

  it('breaks the line at suppressed values, marks them and offers a table', () => {
    const { container } = render(
      <TimeSeriesChart
        label="Zitatquote"
        series={[{ id: 'rate', label: 'Quote' }]}
        points={points}
        granularity="day"
        maximum={1}
        formatValue={(value) => `${value * 100}%`}
      />,
    );
    expect(container.querySelectorAll('.pulse-chart-line')).toHaveLength(1);
    expect(container.querySelectorAll('.pulse-chart-hidden')).toHaveLength(1);
    expect(container.querySelectorAll('.pulse-chart-point')).toHaveLength(1);
    expect(screen.getByText('Ausgeblendet (Schutz kleiner Gruppen)')).toBeTruthy();
    const cells = [...container.querySelectorAll('tbody td')].map((cell) => cell.textContent);
    expect(cells).toContain('Ausgeblendet');
    expect(cells).toContain('3. Dezember 2026');
  });

  it('marks single suppressed series without shading the period', () => {
    const { container } = render(
      <TimeSeriesChart
        label="Antwortzeit"
        series={[
          { id: 'p50', label: 'P50' },
          { id: 'p95', label: 'P95' },
          { id: 'ttft', label: 'Erstes Token' },
        ]}
        points={[
          { start: '2026-12-01T00:00:00Z', values: { p50: 1, p95: null, ttft: 1 }, suppressed: ['p95'] },
          { start: '2026-12-02T00:00:00Z', values: { p50: 1, p95: null, ttft: null }, suppressed: ['p95', 'ttft'] },
          {
            start: '2026-12-03T00:00:00Z',
            values: { p50: null, p95: null, ttft: null },
            suppressed: ['p50', 'p95', 'ttft'],
          },
        ]}
        granularity="day"
        formatValue={String}
      />,
    );
    expect(container.querySelectorAll('.pulse-chart-hidden')).toHaveLength(1);
    expect([...container.querySelectorAll('[data-gap]')].map((gap) => gap.getAttribute('data-gap'))).toEqual(['ttft']);
    const legend = [...container.querySelectorAll('.pulse-chart-legend li')].map((item) => item.textContent);
    expect(legend).toEqual([
      'P50',
      'P95: ausgeblendet',
      'Erstes Token',
      'Einzelner Wert ausgeblendet',
      'Ausgeblendet (Schutz kleiner Gruppen)',
    ]);
  });

  it('marks incomplete periods and keeps the axis format out of the table', () => {
    const { container } = render(
      <TimeSeriesChart
        label="Token"
        kind="bar"
        series={[{ id: 'input', label: 'Eingabe' }]}
        points={[
          { start: '2026-12-01T00:00:00Z', values: { input: 1200 } },
          { start: '2026-12-02T00:00:00Z', values: { input: 300 }, partial: true },
        ]}
        granularity="day"
        formatValue={(value) => `genau ${value}`}
        formatAxis={(value) => `ca. ${value}`}
      />,
    );
    const cells = [...container.querySelectorAll('tbody td')].map((cell) => cell.textContent);
    expect(cells).toEqual(['1. Dezember 2026', 'genau 1200', '2. Dezember 2026 (unvollständig)', 'genau 300']);
    expect(container.querySelector('.pulse-chart-axis')?.textContent).toMatch(/^ca\. /);
    const bars = [...container.querySelectorAll('path[data-series]')];
    expect(bars.map((bar) => bar.hasAttribute('fill-opacity'))).toEqual([false, true]);
    expect(screen.getByText('Unvollständiger Zeitraum')).toBeTruthy();
  });

  it('reads out values with the keyboard', () => {
    const { container } = render(
      <TimeSeriesChart
        label="Anfragen"
        kind="bar"
        series={[{ id: 'rate', label: 'Quote' }]}
        points={points}
        granularity="day"
        formatValue={String}
      />,
    );
    const chart = screen.getByRole('img');
    fireEvent.keyDown(chart, { key: 'ArrowRight' });
    fireEvent.keyDown(chart, { key: 'ArrowRight' });
    expect(container.querySelector('.pulse-chart-tooltip')?.textContent).toContain('0.7');
    fireEvent.keyDown(chart, { key: 'Escape' });
    expect(container.querySelector('.pulse-chart-tooltip')).toBeNull();
    expect(container.querySelectorAll('path[data-series]')).toHaveLength(3);
  });

  it('follows the container width even when data arrives after the first render', () => {
    let resize: ResizeObserverCallback = () => {};
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(callback: ResizeObserverCallback) {
          resize = callback;
        }
        observe() {}
        disconnect() {}
      },
    );
    const chart = (data: typeof points) => (
      <TimeSeriesChart label="Quote" series={[{ id: 'rate', label: 'Quote' }]} points={data} granularity="day" formatValue={String} />
    );
    const { rerender } = render(chart([]));
    rerender(chart(points));
    act(() => resize([{ contentRect: { width: 320 } } as ResizeObserverEntry], {} as ResizeObserver));
    expect(screen.getByRole('img').getAttribute('viewBox')).toBe('0 0 320 240');
  });

  it('shows an empty state and never draws a suppressed bar', () => {
    const { container } = withSession(
      <>
        <TimeSeriesChart label="Leer" series={[{ id: 'a', label: 'A' }]} points={[]} granularity="day" formatValue={String} />
        <BarList
          label="Gruppen"
          formatValue={String}
          items={[
            { key: 'a', label: 'A', value: 4, n: 9 },
            { key: 'b', label: 'B', value: null, n: null, suppressed: true },
          ]}
        />
      </>,
    );
    expect(screen.getByText('Keine Daten für diesen Zeitraum')).toBeTruthy();
    expect(container.querySelectorAll('.pulse-bar-fill')).toHaveLength(1);
    expect(screen.getByText('Ausgeblendet')).toBeTruthy();
  });
});

describe('PagedTable', () => {
  const load = vi.fn<(cursor: string | undefined) => Promise<CursorPage<{ id: string }>>>();

  function Table({ filter = 'x' }: { filter?: string }) {
    const pages = useCursorPages(filter, load);
    return (
      <PagedTable
        caption="Liste"
        pages={pages}
        rowKey={(row) => row.id}
        columns={[{ key: 'id', header: 'ID', render: (row) => row.id }]}
      />
    );
  }

  beforeEach(() => load.mockReset());

  it('walks cursors forwards and backwards and restarts when the filter changes', async () => {
    load.mockImplementation(async (cursor) =>
      cursor ? { items: [{ id: 'second' }], next_cursor: null } : { items: [{ id: 'first' }], next_cursor: 'c1' },
    );
    const { rerender } = render(<Table />);
    await screen.findByText('first');
    fireEvent.click(screen.getByRole('button', { name: 'Nächste' }));
    await screen.findByText('second');
    expect(screen.getByText('Seite 2')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Nächste' })).toHaveProperty('disabled', true);
    fireEvent.click(screen.getByRole('button', { name: 'Vorherige' }));
    await screen.findByText('first');
    fireEvent.click(screen.getByRole('button', { name: 'Nächste' }));
    await screen.findByText('second');
    rerender(<Table filter="y" />);
    await screen.findByText('first');
    expect(load.mock.lastCall?.[0]).toBeUndefined();
  });

  it('shows a readable error and retries', async () => {
    load.mockRejectedValueOnce(new PulseApiError(503, 'unavailable'));
    render(<Table />);
    expect((await screen.findByRole('alert')).textContent).toContain('Datenspeicher');
    load.mockResolvedValue({ items: [], next_cursor: null });
    fireEvent.click(screen.getByRole('button', { name: 'Erneut versuchen' }));
    await screen.findByText('Keine Einträge');
  });
});

describe('Dialog', () => {
  const open = () => {
    const onClose = vi.fn();
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
    };
    render(
      <Dialog title="Hochladen" onClose={onClose}>
        <input type="file" aria-label="Datei" />
      </Dialog>,
    );
    return { onClose, dialog: screen.getByRole('dialog'), input: screen.getByLabelText('Datei') };
  };

  it('closes on Escape but not when the file picker is cancelled', () => {
    const { onClose, dialog, input } = open();
    fireEvent(input, new Event('cancel', { bubbles: true }));
    expect(onClose).not.toHaveBeenCalled();
    fireEvent(dialog, new Event('cancel', { cancelable: true }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('closes on a backdrop click but not when a selection ends there', () => {
    const { onClose, dialog, input } = open();
    fireEvent.pointerDown(input);
    fireEvent.click(dialog);
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.pointerDown(dialog);
    fireEvent.click(dialog);
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe('FilterBar', () => {
  const filters: Filters = {
    installationId: 'a',
    range: 'last-3-months',
    from: '2026-11-25',
    to: '2026-12-22',
    botId: null,
    collection: null,
    metadataKey: null,
    metadataValue: null,
  };

  it('commits selections immediately and text on Enter', () => {
    const onChange = vi.fn();
    withSession(<FilterBar filters={filters} onChange={onChange} onReset={() => {}} />, { installations: ['a', 'b'] });
    fireEvent.change(screen.getByLabelText('Wissensbereich'), { target: { value: 'billing' } });
    expect(onChange).toHaveBeenLastCalledWith({ collection: 'billing' });
    fireEvent.change(screen.getByLabelText('Installation'), { target: { value: 'b' } });
    expect(onChange).toHaveBeenLastCalledWith({ installationId: 'b' });
    const bot = screen.getByLabelText('Bot-ID (exakt)');
    fireEvent.change(bot, { target: { value: ' service ' } });
    expect(onChange).toHaveBeenCalledTimes(2);
    fireEvent.keyDown(bot, { key: 'Enter' });
    expect(onChange).toHaveBeenLastCalledWith({ botId: 'service' });
    expect(screen.getByLabelText('Wert')).toHaveProperty('disabled', true);
    expect(screen.getByText('Tagesgrenzen in UTC')).toBeTruthy();
  });

  it('commits only the end of a custom range that was changed', () => {
    const onChange = vi.fn();
    const custom: Filters = { ...filters, range: 'custom', from: '2026-10-01', to: '2026-10-15' };
    withSession(<FilterBar filters={custom} onChange={onChange} onReset={() => {}} botOptions={['service']} />);
    const enter = (label: string, value: string) => {
      const input = screen.getByLabelText(label);
      fireEvent.change(input, { target: { value } });
      fireEvent.blur(input);
    };
    enter('Von', '2026-11-01');
    expect(onChange).toHaveBeenLastCalledWith({ from: '2026-11-01' });
    enter('Bis', '2026-09-20');
    expect(onChange).toHaveBeenLastCalledWith({ to: '2026-09-20' });
    enter('Bis', '2026-10-20');
    expect(onChange).toHaveBeenLastCalledWith({ to: '2026-10-20' });
    expect(within(screen.getByLabelText('Bot')).getByRole('option', { name: 'service' })).toBeTruthy();
  });
});

describe('LoginForm', () => {
  it('posts the token once, never stores it and explains a rejection', async () => {
    const fetchMock = vi.fn<typeof fetch>(async (_, init) =>
      init?.method === 'POST' ? jsonResponse({ code: 'invalid_token', detail: null }, 401) : jsonResponse({ me: null }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const { container } = render(<LoginForm returnTo={null} expired />);
    expect(screen.getByRole('alert').textContent).toContain('abgelaufen');
    const form = container.querySelector('form');
    expect(form?.method).toBe('post');
    fireEvent.change(screen.getByLabelText('API-Token'), { target: { value: TOKEN } });
    await act(async () => {
      fireEvent.submit(form!);
    });
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('ungültig'));
    expect(fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1);
    expect(document.cookie).not.toContain(TOKEN);
    expect(JSON.stringify({ ...window.localStorage, ...window.sessionStorage })).not.toContain(TOKEN);
    expect(window.location.href).not.toContain(TOKEN);
  });
});
