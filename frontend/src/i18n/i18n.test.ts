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

  it('knows only existing keys', () => {
    expect(hasMessage('common.outcome.no_context')).toBe(true);
    expect(hasMessage('common.outcome.toString')).toBe(false);
    expect(hasMessage('other.title')).toBe(false);
  });
});
