import 'server-only';
import { publicUrlProblem, sessionSecretProblem } from './config';

export function exitOnInvalidConfiguration(): void {
  const problem = sessionSecretProblem() ?? publicUrlProblem();
  if (!problem) return;
  console.error(`Refusing to start: ${problem}`);
  process.exit(1);
}
