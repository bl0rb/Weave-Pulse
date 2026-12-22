'use client';

import { useState, type ReactNode } from 'react';
import { RotateCcw } from 'lucide-react';
import { useI18n } from '@/i18n/provider';
import { RANGE_PRESETS, isDay, type FilterRange, type Filters } from '@/lib/filters';
import { useSession } from '@/lib/session-context';
import { Button } from './button';

export function SelectFilter({
  label,
  value,
  options,
  onChange,
  anyLabel,
}: {
  label: string;
  value: string | null;
  options: readonly (string | { value: string; label: string })[];
  onChange: (value: string | null) => void;
  anyLabel?: string | null;
}) {
  const { t } = useI18n();
  const items = options.map((option) => (typeof option === 'string' ? { value: option, label: option } : option));
  const unlisted = value !== null && !items.some((item) => item.value === value);
  return (
    <label>
      {label}
      <select value={value ?? ''} onChange={(event) => onChange(event.target.value || null)}>
        {anyLabel !== null && <option value="">{anyLabel ?? t('common.all')}</option>}
        {unlisted && <option value={value}>{value}</option>}
        {items.map((item) => (
          <option key={item.value} value={item.value}>
            {item.label}
          </option>
        ))}
      </select>
    </label>
  );
}

export function TextFilter({
  label,
  value,
  onCommit,
  placeholder,
  disabled,
}: {
  label: string;
  value: string | null;
  onCommit: (value: string | null) => void;
  placeholder?: string;
  disabled?: boolean;
}) {
  const [draft, setDraft] = useState({ source: value, text: value ?? '' });
  const text = draft.source === value ? draft.text : (value ?? '');
  const commit = () => {
    const next = text.trim() || null;
    if (next !== value) onCommit(next);
  };
  return (
    <label>
      {label}
      <input
        type="text"
        value={text}
        placeholder={placeholder}
        disabled={disabled}
        maxLength={200}
        onChange={(event) => setDraft({ source: value, text: event.target.value })}
        onBlur={commit}
        onKeyDown={(event) => {
          if (event.key === 'Enter') commit();
        }}
      />
    </label>
  );
}

function DayFilter({
  label,
  value,
  onCommit,
}: {
  label: string;
  value: string;
  onCommit: (value: string) => void;
}) {
  return (
    <label>
      {label}
      <input
        key={value}
        type="date"
        defaultValue={value}
        onBlur={(event) => {
          const next = event.target.value;
          if (next === value) return;
          if (isDay(next)) onCommit(next);
          else event.target.value = value;
        }}
        onKeyDown={(event) => {
          if (event.key === 'Enter') event.currentTarget.blur();
        }}
      />
    </label>
  );
}

export function FilterBar({
  filters,
  onChange,
  onReset,
  botOptions,
  metadata = true,
  children,
}: {
  filters: Filters;
  onChange: (filters: Filters) => void;
  onReset: () => void;
  botOptions?: readonly string[];
  metadata?: boolean;
  children?: ReactNode;
}) {
  const { t } = useI18n();
  const { me } = useSession();
  const patch = (change: Partial<Filters>) => onChange({ ...filters, ...change });
  return (
    <section className="portal-panel pulse-filter-bar" aria-label={t('common.filters.label')}>
      <label>
        {t('common.filters.range')}
        <select value={filters.range} onChange={(event) => patch({ range: event.target.value as FilterRange })}>
          {[...RANGE_PRESETS, 'custom' as const].map((range) => (
            <option key={range} value={range}>
              {t(`common.filters.range.${range}`)}
            </option>
          ))}
        </select>
      </label>
      {filters.range === 'custom' && (
        <>
          <DayFilter
            label={t('common.filters.from')}
            value={filters.from}
            onCommit={(from) => patch({ from, to: from > filters.to ? from : filters.to })}
          />
          <DayFilter
            label={t('common.filters.to')}
            value={filters.to}
            onCommit={(to) => patch({ from: to < filters.from ? to : filters.from, to })}
          />
        </>
      )}
      {me.installations.length > 1 && (
        <SelectFilter
          label={t('common.filters.installation')}
          value={filters.installationId}
          options={me.installations}
          anyLabel={null}
          onChange={(installationId) => patch({ installationId })}
        />
      )}
      {botOptions ? (
        <SelectFilter
          label={t('common.filters.bot')}
          value={filters.botId}
          options={botOptions}
          onChange={(botId) => patch({ botId })}
        />
      ) : (
        <TextFilter
          label={t('common.filters.botExact')}
          value={filters.botId}
          placeholder={t('common.all')}
          onCommit={(botId) => patch({ botId })}
        />
      )}
      <SelectFilter
        label={t('common.filters.collection')}
        value={filters.collection}
        options={me.allowed_collections}
        onChange={(collection) => patch({ collection })}
      />
      {metadata && (
        <>
          <TextFilter
            label={t('common.filters.metadataKey')}
            value={filters.metadataKey}
            placeholder="document_type"
            onCommit={(metadataKey) =>
              patch({ metadataKey, metadataValue: metadataKey ? filters.metadataValue : null })
            }
          />
          <TextFilter
            label={t('common.filters.metadataValue')}
            value={filters.metadataValue}
            placeholder={t('common.filters.anyValue')}
            disabled={!filters.metadataKey}
            onCommit={(metadataValue) => patch({ metadataValue })}
          />
        </>
      )}
      {children}
      <span className="pulse-filter-note">{t('common.filters.utcDays')}</span>
      <Button type="button" variant="ghost" onClick={onReset}>
        <RotateCcw size={15} aria-hidden="true" />
        {t('common.reset')}
      </Button>
    </section>
  );
}
