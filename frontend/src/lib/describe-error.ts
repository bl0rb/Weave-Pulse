import { hasMessage, type MessageKey, type MessageVars } from '@/i18n/messages';
import { PulseApiError } from './pulse-error';

export function describeError(error: unknown, t: (key: MessageKey, vars?: MessageVars) => string): string {
  if (!(error instanceof PulseApiError)) return t('common.error.unexpected');
  const key = `common.error.${error.code}`;
  const message = hasMessage(key) ? t(key) : t('common.error.generic', { status: error.status });
  return error.code === 'validation_error' && error.detail ? `${message} ${error.detail}` : message;
}
