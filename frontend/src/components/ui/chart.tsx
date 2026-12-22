'use client';

import { useCallback, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from 'react';
import { EyeOff } from 'lucide-react';
import { useI18n } from '@/i18n/provider';
import { axisTicks, lineSegments } from '@/lib/chart-scale';
import type { Granularity } from '@/lib/pulse-types';
import { SuppressedValue } from './kpi-card';
import { EmptyState } from './states';

const CHART_COLORS = ['var(--chart-1)', 'var(--chart-2)', 'var(--chart-3)', 'var(--chart-4)'] as const;
const DEFAULT_WIDTH = 720;
const MARGIN = { top: 10, right: 14, bottom: 26, left: 56 };
const MIN_LABEL_WIDTH = 72;
const MAX_BAR_WIDTH = 24;
const BAR_GAP = 2;
const TOOLTIP_WIDTH = 240;
const MAX_GAP_WIDTH = 12;
const GAP_SPACING = 5;
const PARTIAL_OPACITY = 0.45;

export interface ChartSeries {
  id: string;
  label: string;
}

export interface ChartPoint {
  start: string;
  values: Record<string, number | null>;
  suppressed?: readonly string[];
  partial?: boolean;
}

export type ChartSeriesList =
  | readonly [ChartSeries]
  | readonly [ChartSeries, ChartSeries]
  | readonly [ChartSeries, ChartSeries, ChartSeries]
  | readonly [ChartSeries, ChartSeries, ChartSeries, ChartSeries];

const seriesColor = (index: number) => ({ '--c': CHART_COLORS[index] }) as CSSProperties;

function periodOptions(granularity: Granularity, long: boolean): Intl.DateTimeFormatOptions {
  if (granularity === 'month') return { month: long ? 'long' : 'short', year: 'numeric', timeZone: 'UTC' };
  return long
    ? { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }
    : { day: 'numeric', month: 'short', timeZone: 'UTC' };
}

function barPath(x: number, width: number, top: number, base: number): string {
  const radius = Math.min(4, width / 2, base - top);
  return `M${x} ${base}V${top + radius}Q${x} ${top} ${x + radius} ${top}H${x + width - radius}Q${x + width} ${top} ${x + width} ${top + radius}V${base}Z`;
}

export function TimeSeriesChart({
  label,
  kind = 'line',
  series,
  points,
  granularity,
  formatValue,
  formatAxis = formatValue,
  maximum,
  integer = false,
  height = 240,
}: {
  label: string;
  kind?: 'line' | 'bar';
  series: ChartSeriesList;
  points: readonly ChartPoint[];
  granularity: Granularity;
  formatValue: (value: number) => string;
  formatAxis?: (value: number) => string;
  maximum?: number;
  integer?: boolean;
  height?: number;
}) {
  const { t, formatDate } = useI18n();
  const [width, setWidth] = useState(DEFAULT_WIDTH);
  const [active, setActive] = useState<number | null>(null);

  const observeFrame = useCallback((frame: HTMLDivElement) => {
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width > 0) setWidth(Math.round(entry.contentRect.width));
    });
    observer.observe(frame);
    return () => observer.disconnect();
  }, []);

  const values = points.flatMap((point) => series.map(({ id }) => point.values[id] ?? null));
  const known = values.filter((value) => value !== null);
  const isSuppressed = (point: ChartPoint, id: string) => point.suppressed?.includes(id) ?? false;
  const anySuppressed = points.some((point) => series.some(({ id }) => isSuppressed(point, id)));
  const isShaded = (point: ChartPoint) => series.every(({ id }) => isSuppressed(point, id));
  const hiddenSeries = new Set(
    series
      .filter(
        ({ id }) =>
          points.some((point) => isSuppressed(point, id)) &&
          points.every((point) => isSuppressed(point, id) || (point.values[id] ?? null) === null),
      )
      .map(({ id }) => id),
  );
  const isGap = (point: ChartPoint, id: string) =>
    isSuppressed(point, id) && !isShaded(point) && !hiddenSeries.has(id);
  const anyShaded = points.some(isShaded);
  const anyGap = points.some((point) => series.some(({ id }) => isGap(point, id)));
  const anyPartialBar = kind === 'bar' && points.some((point) => point.partial);
  if (known.length === 0 && !anySuppressed) return <EmptyState title={t('common.chart.noData')} />;

  const ticks = axisTicks(maximum ?? Math.max(0, ...known), { integer });
  const top = ticks[ticks.length - 1];
  const plotWidth = Math.max(1, width - MARGIN.left - MARGIN.right);
  const plotHeight = height - MARGIN.top - MARGIN.bottom;
  const base = MARGIN.top + plotHeight;
  const slot = plotWidth / points.length;
  const x = (index: number) => MARGIN.left + slot * (index + 0.5);
  const y = (value: number) => base - (Math.min(value, top) / top) * plotHeight;
  const labelEvery = Math.max(1, Math.ceil(MIN_LABEL_WIDTH / slot));
  const barWidth = Math.max(1, Math.min(MAX_BAR_WIDTH, (slot * 0.7) / series.length - BAR_GAP));
  const barOffset = (seriesIndex: number) =>
    (seriesIndex - series.length / 2) * (barWidth + BAR_GAP) + BAR_GAP / 2;
  const activeIndex = active !== null && active < points.length ? active : null;
  const activePoint = activeIndex === null ? null : points[activeIndex];

  const cellText = (point: ChartPoint, id: string) => {
    if (isSuppressed(point, id)) return t('common.suppressed');
    const value = point.values[id];
    return value === null || value === undefined ? '–' : formatValue(value);
  };

  const periodText = (point: ChartPoint) => {
    const period = formatDate(point.start, periodOptions(granularity, true));
    return point.partial ? t('common.chart.partialPeriod', { period }) : period;
  };

  function onPointerMove(event: PointerEvent<SVGSVGElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();
    const position = ((event.clientX - bounds.left) / bounds.width) * width;
    setActive(Math.max(0, Math.min(points.length - 1, Math.floor((position - MARGIN.left) / slot))));
  }

  function onKeyDown(event: KeyboardEvent<SVGSVGElement>) {
    const last = points.length - 1;
    const targets: Record<string, number> = {
      ArrowRight: Math.min(last, (activeIndex ?? -1) + 1),
      ArrowLeft: Math.max(0, (activeIndex ?? points.length) - 1),
      Home: 0,
      End: last,
    };
    if (event.key === 'Escape') setActive(null);
    if (!(event.key in targets)) return;
    event.preventDefault();
    setActive(targets[event.key]);
  }

  return (
    <div className="pulse-chart">
      {(series.length > 1 || anyShaded || anyPartialBar) && (
        <ul className="pulse-chart-legend">
          {series.length > 1 &&
            series.map(({ id, label: name }, index) => (
              <li key={id}>
                <span className="pulse-chart-key" data-kind={kind} style={seriesColor(index)} />
                {hiddenSeries.has(id) ? t('common.chart.hiddenSeries', { name }) : name}
                {hiddenSeries.has(id) && <EyeOff size={13} aria-hidden="true" />}
              </li>
            ))}
          {anyGap && (
            <li>
              <span className="pulse-chart-key" data-kind="gap" />
              {t('common.chart.gapLegend')}
            </li>
          )}
          {anyPartialBar && (
            <li>
              <span className="pulse-chart-key" data-kind="partial" />
              {t('common.chart.partialLegend')}
            </li>
          )}
          {anyShaded && (
            <li>
              <span className="pulse-chart-key" data-kind="hidden" />
              {t('common.chart.suppressedLegend')}
            </li>
          )}
        </ul>
      )}
      <div ref={observeFrame} className="relative">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          aria-label={`${label}. ${t('common.chart.keyboardHint')}`}
          tabIndex={0}
          onPointerMove={onPointerMove}
          onPointerLeave={() => setActive(null)}
          onKeyDown={onKeyDown}
          onBlur={() => setActive(null)}
        >
          {points.map((point, index) =>
            isShaded(point) ? (
              <rect
                key={point.start}
                className="pulse-chart-hidden"
                x={x(index) - slot / 2 + 1}
                y={MARGIN.top}
                width={Math.max(1, slot - 2)}
                height={plotHeight}
              />
            ) : null,
          )}
          {ticks.map((tick) => (
            <g key={tick}>
              <line className="pulse-chart-grid" x1={MARGIN.left} x2={width - MARGIN.right} y1={y(tick)} y2={y(tick)} />
              <text className="pulse-chart-axis" x={MARGIN.left - 8} y={y(tick)} dy="0.32em" textAnchor="end">
                {formatAxis(tick)}
              </text>
            </g>
          ))}
          {points.map((point, index) =>
            index % labelEvery === 0 ? (
              <text key={point.start} className="pulse-chart-axis" x={x(index)} y={height - 6} textAnchor="middle">
                {formatDate(point.start, periodOptions(granularity, false))}
              </text>
            ) : null,
          )}
          {activeIndex !== null && kind === 'line' && (
            <line className="pulse-chart-cursor" x1={x(activeIndex)} x2={x(activeIndex)} y1={MARGIN.top} y2={base} />
          )}
          {series.map(({ id }, seriesIndex) => {
            const row = points.map((point) => (isSuppressed(point, id) ? null : (point.values[id] ?? null)));
            const color = CHART_COLORS[seriesIndex];
            const gapWidth = kind === 'bar' ? barWidth : Math.max(3, Math.min(MAX_GAP_WIDTH, slot - 4));
            const gaps = points.map((point, index) => {
              if (!isGap(point, id)) return null;
              const left = x(index) + (kind === 'bar' ? barOffset(seriesIndex) : -gapWidth / 2);
              const level = base - 3 - (kind === 'bar' ? 0 : seriesIndex * GAP_SPACING);
              return (
                <line
                  key={`gap-${point.start}`}
                  className="pulse-chart-gap"
                  data-gap={id}
                  stroke={color}
                  x1={left}
                  x2={left + gapWidth}
                  y1={level}
                  y2={level}
                />
              );
            });
            if (kind === 'bar') {
              return (
                <g key={id} fill={color}>
                  {row.map((value, index) =>
                    value !== null && value > 0 ? (
                      <path
                        key={points[index].start}
                        data-series={id}
                        opacity={activeIndex === null || activeIndex === index ? 1 : 0.55}
                        fillOpacity={points[index].partial ? PARTIAL_OPACITY : undefined}
                        d={barPath(x(index) + barOffset(seriesIndex), barWidth, y(value), base)}
                      />
                    ) : null,
                  )}
                  {gaps}
                </g>
              );
            }
            const segments = lineSegments(row);
            const dots = new Set(segments.flatMap((segment) => (segment.length === 1 ? segment : [])));
            const lastSegment = segments[segments.length - 1];
            if (lastSegment) dots.add(lastSegment[lastSegment.length - 1]);
            if (activeIndex !== null && row[activeIndex] !== null) dots.add(activeIndex);
            return (
              <g key={id}>
                {segments
                  .filter((segment) => segment.length > 1)
                  .map((segment) => (
                    <path
                      key={segment[0]}
                      data-series={id}
                      className="pulse-chart-line"
                      stroke={color}
                      d={segment.map((index, step) => `${step ? 'L' : 'M'}${x(index)} ${y(row[index] ?? 0)}`).join('')}
                    />
                  ))}
                {[...dots].map((index) => (
                  <circle
                    key={index}
                    className="pulse-chart-point"
                    cx={x(index)}
                    cy={y(row[index] ?? 0)}
                    r={4.5}
                    fill={color}
                  />
                ))}
                {gaps}
              </g>
            );
          })}
        </svg>
        <div aria-live="polite">
          {activePoint !== null && activeIndex !== null && (
            <div
              className="pulse-chart-tooltip"
              style={
                x(activeIndex) + TOOLTIP_WIDTH + 12 > width
                  ? { right: Math.max(0, width - x(activeIndex) + 12) }
                  : { left: x(activeIndex) + 12 }
              }
            >
              {periodText(activePoint)}
              <dl>
                {series.map(({ id, label: name }, index) => (
                  <div key={id}>
                    <dt>{name}</dt>
                    <dd>
                      <strong>{cellText(activePoint, id)}</strong>
                    </dd>
                    <span className="pulse-chart-key" data-kind="line" style={seriesColor(index)} />
                  </div>
                ))}
              </dl>
            </div>
          )}
        </div>
      </div>
      <details className="pulse-chart-table">
        <summary>{t('common.chart.table')}</summary>
        <div className="portal-table-scroll" role="region" aria-label={label} tabIndex={0}>
          <table className="portal-table">
            <caption className="sr-only">{label}</caption>
            <thead>
              <tr>
                <th scope="col">{t('common.chart.period')}</th>
                {series.map(({ id, label: name }) => (
                  <th key={id} scope="col" className="pulse-table-numeric">
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {points.map((point) => (
                <tr key={point.start}>
                  <td>{periodText(point)}</td>
                  {series.map(({ id }) => (
                    <td key={id} className="pulse-table-numeric">
                      {cellText(point, id)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}

export interface BarListItem {
  key: string;
  label: string;
  value: number | null;
  n?: number | null;
  suppressed?: boolean;
}

export function BarList({
  label,
  items,
  formatValue,
  maximum,
}: {
  label: string;
  items: readonly BarListItem[];
  formatValue: (value: number) => string;
  maximum?: number;
}) {
  const { t, formatNumber } = useI18n();
  if (items.length === 0) return <EmptyState title={t('common.empty')} />;
  const top = maximum ?? Math.max(0, ...items.map((item) => (item.suppressed ? 0 : (item.value ?? 0))));
  return (
    <ul className="pulse-bar-list" aria-label={label}>
      {items.map((item) => (
        <li key={item.key}>
          <span className="pulse-bar-list-head">
            <span>{item.label}</span>
            <span>
              {item.suppressed ? (
                <SuppressedValue />
              ) : (
                <>
                  <strong>{item.value === null ? '–' : formatValue(item.value)}</strong>
                  {item.n !== null && item.n !== undefined && (
                    <> · {t('common.kpi.sample', { n: formatNumber(item.n) })}</>
                  )}
                </>
              )}
            </span>
          </span>
          <span className="pulse-bar-track" aria-hidden="true">
            {!item.suppressed && item.value !== null && item.value > 0 && top > 0 && (
              <span className="pulse-bar-fill" style={{ width: `${Math.min(100, (item.value / top) * 100)}%` }} />
            )}
          </span>
        </li>
      ))}
    </ul>
  );
}
