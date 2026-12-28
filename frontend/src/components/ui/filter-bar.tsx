'use client';

import { useState, type ReactNode } from 'react';
import { RotateCcw } from 'lucide-react';
import { useI18n } from '@/i18n/provider';
import { collectionLabel } from '@/lib/collections';
import { RANGE_PRESETS, isDay, type FilterRange, type Filters } from '@/lib/filters';
import { useSession } from '@/lib/session-context';
import { Button } from './button';

export function SelectFilter({
  label,
  value,
  options,
  onChange,
  anyLabel,
  labelFor = (option) => option,
}: {
  label: string;
  value: string | null;
  options: readonly (string | { value: string; label: string })[];
  onChange: (value: string | null) => void;
  anyLabel?: string | null;
  labelFor?: (option: string) => string;
}) {
  const { t } = useI18n();
  const items = options.map((option) => (typeof option === 'string' ? { value: option, label: labelFor(option) } : option));
  const unlisted = value !== null && !items.some((item) => item.value === value);
  return (
    <label>
      {label}
      <select value={value ?? ''} onChange={(event) => onChange(event.target.value || null)}>
        {anyLabel !== null && <option value="">{anyLabel ?? t('common.all')}</option>}
        {unlisted && <option value={value}>{labelFor(value)}</option>}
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
  onChange: (change: Partial<Filters>) => void;
  onReset: () => void;
  botOptions?: readonly string[];
  metadata?: boolean;
  children?: ReactNode;
}) {
  const { t } = useI18n();
  const { me } = useSession();
  return (
    <section className="portal-panel pulse-filter-bar" aria-label={t('common.filters.label')}>
      <label>
        {t('common.filters.range')}
        <select value={filters.range} onChange={(event) => onChange({ range: event.target.value as FilterRange })}>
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
            onCommit={(from) => onChange({ from })}
          />
          <DayFilter
            label={t('common.filters.to')}
            value={filters.to}
            onCommit={(to) => onChange({ to })}
          />
        </>
      )}
      {me.installations.length > 1 && (
        <SelectFilter
          label={t('common.filters.installation')}
          value={filters.installationId}
          options={me.installations}
          anyLabel={null}
          onChange={(installationId) => onChange({ installationId })}
        />
      )}
      {botOptions ? (
        <SelectFilter
          label={t('common.filters.bot')}
          value={filters.botId}
          options={botOptions}
          onChange={(botId) => onChange({ botId })}
        />
      ) : (
        <TextFilter
          label={t('common.filters.botExact')}
          value={filters.botId}
          placeholder={t('common.all')}
          onCommit={(botId) => onChange({ botId })}
        />
      )}
      <SelectFilter
        label={t('common.filters.collection')}
        value={filters.collection}
        options={me.allowed_collections}
        labelFor={(value) => collectionLabel(value, t)}
        onChange={(collection) => onChange({ collection })}
      />
      {metadata && (
        <>
          <TextFilter
            label={t('common.filters.metadataKey')}
            value={filters.metadataKey}
            placeholder="document_type"
            onCommit={(metadataKey) => onChange({ metadataKey })}
          />
          <TextFilter
            label={t('common.filters.metadataValue')}
            value={filters.metadataValue}
            placeholder={t('common.filters.anyValue')}
            disabled={!filters.metadataKey}
            onCommit={(metadataValue) => onChange({ metadataValue })}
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
