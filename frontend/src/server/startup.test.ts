import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { SESSION_SECRET } from '@/test-stubs/fixtures';
import { exitOnInvalidConfiguration } from './startup';

const exit = vi.fn();
const log = vi.fn();

beforeEach(() => {
  vi.stubEnv('PULSE_UI_SESSION_SECRET', SESSION_SECRET);
  vi.stubEnv('PULSE_UI_BASE_URL', '');
  vi.spyOn(process, 'exit').mockImplementation(exit as never);
  vi.spyOn(console, 'error').mockImplementation(log);
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
  exit.mockReset();
  log.mockReset();
});

it.each([
  'pulse.example.com',
  'pulse.example.com:443',
  'ftp://pulse.example.com',
  'https:pulse.example.com',
  'https://',
])('refuses to start with the public address %s', (address) => {
  vi.stubEnv('PULSE_UI_BASE_URL', address);
  exitOnInvalidConfiguration();
  expect(exit).toHaveBeenCalledExactlyOnceWith(1);
  expect(log).toHaveBeenCalledExactlyOnceWith(expect.stringMatching(/^Refusing to start: PULSE_UI_BASE_URL /));
});

it.each(['', '  ', 'http://localhost:3090', 'https://pulse.example.com', ' HTTPS://pulse.example.com/ui '])(
  'starts with the public address "%s"',
  (address) => {
    vi.stubEnv('PULSE_UI_BASE_URL', address);
    exitOnInvalidConfiguration();
    expect(exit).not.toHaveBeenCalled();
    expect(log).not.toHaveBeenCalled();
  },
);

it('still refuses to start with a weak session secret', () => {
  vi.stubEnv('PULSE_UI_SESSION_SECRET', 'short');
  exitOnInvalidConfiguration();
  expect(exit).toHaveBeenCalledExactlyOnceWith(1);
  expect(log).toHaveBeenCalledExactlyOnceWith(expect.stringContaining('PULSE_UI_SESSION_SECRET'));
});
