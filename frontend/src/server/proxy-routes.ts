import 'server-only';

const UUID = '[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}';
const NAME = '[A-Za-z0-9][A-Za-z0-9._-]{0,199}';

const GOLDEN_SET = new RegExp(`^/golden-sets/${NAME}/[0-9]{1,10}$`);

export type ProxiedMethod = 'GET' | 'POST' | 'DELETE';

const ROUTES: Record<ProxiedMethod, RegExp[]> = {
  GET: [
    /^\/me$/,
    /^\/analytics\/summary$/,
    /^\/answers$/,
    new RegExp(`^/answers/${UUID}$`),
    /^\/golden-sets$/,
    GOLDEN_SET,
    /^\/eval\/runs$/,
    new RegExp(`^/eval/runs/${UUID}(?:/compare|/reports)?$`),
  ],
  POST: [/^\/golden-sets$/, /^\/eval\/runs$/, new RegExp(`^/eval/runs/${UUID}/(?:cancel|reports)$`)],
  DELETE: [GOLDEN_SET, new RegExp(`^/eval/reports/${UUID}$`)],
};

export function isProxiedRoute(method: ProxiedMethod, path: string): boolean {
  return ROUTES[method].some((pattern) => pattern.test(path));
}
