'use client';

import { LOCALES, type LocalePreference } from './config';
import { useI18n } from './provider';

const OPTIONS: LocalePreference[] = ['auto', ...LOCALES];

export function LanguageSwitch({ className }: { className?: string }) {
  const { preference, setLocale, t } = useI18n();
  return (
    <div role="group" aria-label={t('common.language')} className={`portal-lang-switch ${className ?? ''}`}>
      {OPTIONS.map((option) => (
        <button
          key={option}
          type="button"
          lang={option === 'auto' ? undefined : option}
          title={option === 'auto' ? t('common.language.autoHint') : undefined}
          aria-pressed={preference === option}
          onClick={() => setLocale(option)}
        >
          {t(`common.language.${option}`)}
        </button>
      ))}
    </div>
  );
}
