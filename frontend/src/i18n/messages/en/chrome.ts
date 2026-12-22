import type { chrome as de } from '../de/chrome';

export const chrome: Record<keyof typeof de, string> = {
  subtitle: 'Pulse · Answer quality',
  mainNav: 'Main navigation',
  menuOpen: 'Open menu',
  colorScheme: 'Color scheme',
  'theme.light': 'Light color scheme',
  'theme.dark': 'Dark color scheme',
  logout: 'Sign out',
  logoutFailed: 'Signing out failed. Please try again.',
  allInstallations: 'All installations',

  'nav.overview': 'Overview',
  'nav.answers': 'Answers',
  'nav.benchmarks': 'Benchmarks',
  'nav.gaps': 'Knowledge gaps',

  'login.title': 'Sign in',
  'login.subtitle': 'Sign in with a Pulse API token.',
  'login.tokenLabel': 'API token',
  'login.submit': 'Sign in',
  'login.pending': 'Checking …',
  'login.expired': 'Your session has expired. Please sign in again.',

  'gate.title': 'No access',
  'gate.text': 'This view needs a token with one of these permissions: {scopes}.',
  'unavailable.title': 'Pulse service unavailable',
  'unavailable.text': 'Your session could not be checked. Please try again in a moment.',
  'notFound.title': 'Page not found',
  'notFound.text': 'This page does not exist, or no longer exists.',
  'notFound.action': 'Go to the start page',
};
