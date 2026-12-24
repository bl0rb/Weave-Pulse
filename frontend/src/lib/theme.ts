export const THEME_STORAGE_KEY = 'weave-pulse-theme';

export const THEME_INIT_SCRIPT = `
(function () {
  var stored = null;
  try { stored = window.localStorage.getItem('${THEME_STORAGE_KEY}'); } catch (_) {}
  var theme = stored === 'light' || stored === 'dark'
    ? stored
    : (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  document.documentElement.classList.add(theme);
})();`;
