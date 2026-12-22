import 'server-only';
import { sessionSecretProblem } from './config';

export function exitOnInvalidConfiguration(): void {
  const problem = sessionSecretProblem();
  if (!problem) return;
  console.error(`Refusing to start: ${problem}`);
  process.exit(1);
}
