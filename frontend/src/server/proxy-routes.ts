import 'server-only';

const UUID = '[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}';
const NAME = '[A-Za-z0-9][A-Za-z0-9._-]{0,199}';

const ROUTES: Record<'GET' | 'POST', RegExp[]> = {
  GET: [
    /^\/me$/,
    /^\/analytics\/summary$/,
    /^\/answers$/,
    new RegExp(`^/answers/${UUID}$`),
    /^\/golden-sets$/,
    new RegExp(`^/golden-sets/${NAME}/[0-9]{1,9}$`),
    /^\/eval\/runs$/,
    new RegExp(`^/eval/runs/${UUID}(?:/compare)?$`),
  ],
  POST: [/^\/golden-sets$/, /^\/eval\/runs$/, new RegExp(`^/eval/runs/${UUID}/cancel$`)],
};

export function isProxiedRoute(method: 'GET' | 'POST', path: string): boolean {
  return ROUTES[method].some((pattern) => pattern.test(path));
}
