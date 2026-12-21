// process.env without depending on @types/node.
const proc = (globalThis as { process?: { env?: Record<string, string | undefined> } }).process;

export function env(name: string): string | undefined {
  return proc?.env?.[name];
}

/** True when the mock API should replace the real backend (`MOCK_API=1`). */
export const mockEnabled = env('MOCK_API') === '1';
