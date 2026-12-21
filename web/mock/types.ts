// Shared types for the mock API. Kept free of Node type imports (no @types/node in this repo):
// the request/response shapes below are the minimal subset the mock uses.

export type Method = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

export interface MockReq {
  method?: string;
  url?: string;
  headers: Record<string, string | string[] | undefined>;
  on(event: 'data', cb: (chunk: Uint8Array) => void): unknown;
  on(event: 'end', cb: () => void): unknown;
  on(event: 'error', cb: (err: unknown) => void): unknown;
}

export interface MockRes {
  statusCode: number;
  setHeader(name: string, value: string | string[]): unknown;
  end(body?: string | Uint8Array): unknown;
}

/** Per-browser session, held in memory (see state.ts). */
export interface Session {
  id: string;
  authed: boolean;
  name: string | null;
  /** Login attempt timestamps (ms) — the mock's stand-in for the per-IP rate limit. */
  attempts: number[];
}

export interface Ctx {
  method: Method;
  path: string;
  query: URLSearchParams;
  params: Record<string, string>;
  headers: MockReq['headers'];
  session: Session;
  /** Parsed JSON body (undefined when empty). Throws a 400 reply on bad JSON. */
  json<T = unknown>(): Promise<T>;
  /** Raw request body bytes (for chunk uploads etc.). */
  raw(): Promise<Uint8Array>;
}

export interface Reply {
  status?: number; // default 200 (204 when body is undefined)
  body?: unknown; // JSON-encoded unless it is a string or Uint8Array
  headers?: Record<string, string>;
}

export interface Route {
  method: Method;
  /** Path with `:param` segments, e.g. `/api/projects/:id`. */
  path: string;
  /** Reachable without a signed-in session (default false → 401 when signed out). */
  public?: boolean;
  handle(ctx: Ctx): Reply | Promise<Reply>;
}

/** Error reply in the backend's shape: `{ error, code }`. */
export function fail(status: number, error: string, code?: string): Reply {
  return { status, body: { error, code: code ?? `http_${status}` } };
}
