import { describe, expect, it } from 'vitest';
import { LOCALE_COOKIE, resolveLocale } from './config';
import { hasMessage, translate } from './messages';

describe('resolveLocale', () => {
  it('prefers a valid cookie, then Accept-Language, then German', () => {
    expect(resolveLocale('en', 'de-DE')).toBe('en');
    expect(resolveLocale('fr', 'en-US,en;q=0.9')).toBe('en');
    expect(resolveLocale(undefined, 'fr-FR')).toBe('de');
    expect(resolveLocale(null, null)).toBe('de');
  });

  it('uses its own cookie name', () => {
    expect(LOCALE_COOKIE).toBe('weave_pulse_lang');
  });
});

describe('messages', () => {
  it('translates and interpolates', () => {
    expect(translate('de', 'common.kpi.sample', { n: '12' })).toBe('n = 12');
    expect(translate('en', 'chrome.nav.overview')).toBe('Overview');
  });

  it.each([
    'common.error.too_many_group_values',
    'common.error.group_by_conflict',
    'common.error.golden_set_in_use',
    'common.error.golden_set_used_elsewhere',
    'benchmarks.runError.weave_unavailable',
    'benchmarks.runError.nothing_measured',
    'benchmarks.caseError.embedding_error',
    'benchmarks.caseError.fulltext_only',
    'benchmarks.caseError.semantic_only',
    'benchmarks.caseError.rerank_error',
    'benchmarks.caseError.rerank_skipped_timeout',
    'benchmarks.measurement.required_facts',
    'benchmarks.excluded.no_expectation',
  ] as const)('explains %s in both languages', (key) => {
    expect(hasMessage(key)).toBe(true);
    expect(translate('en', key)).not.toBe(translate('de', key));
  });

  it('knows only existing keys', () => {
    expect(hasMessage('common.outcome.no_context')).toBe(true);
    expect(hasMessage('common.outcome.toString')).toBe(false);
    expect(hasMessage('other.title')).toBe(false);
  });
});
