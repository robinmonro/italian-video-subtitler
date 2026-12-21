// Same-origin JSON fetch wrapper. Every non-GET request carries `X-Req: 1`
// (CSRF guard checked by the backend) and a JSON content type.
import { router } from './router.svelte';

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly detail: unknown;

  constructor(status: number, code: string, message: string, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

type Method = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

export interface RequestOptions {
  body?: unknown;
  signal?: AbortSignal;
  headers?: Record<string, string>;
  /** Let the request outlive the page (pagehide saves; body must stay under 64 KB). */
  keepalive?: boolean;
}

const BASE = '/api';

// Called on any 401. The session store replaces this so it can mark itself signed out.
let onUnauthorized: () => void = () => {
  if (router.route.name !== 'login') router.go('/login');
};
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

async function toError(res: Response): Promise<ApiError> {
  let code = `http_${res.status}`;
  let message = res.statusText || 'Request failed';
  let detail: unknown;
  try {
    const data: unknown = await res.json();
    if (data && typeof data === 'object') {
      const d = data as Record<string, unknown>;
      if (typeof d.code === 'string') code = d.code;
      if (typeof d.error === 'string') message = d.error;
      else if (typeof d.message === 'string') message = d.message;
      else if (typeof d.detail === 'string') message = d.detail;
      detail = d.detail ?? d;
    }
  } catch {
    /* non-JSON error body */
  }
  return new ApiError(res.status, code, message, detail);
}

export async function request<T = unknown>(
  method: Method,
  path: string,
  opts: RequestOptions = {},
): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json', ...opts.headers };
  let body: BodyInit | undefined;
  if (method !== 'GET') {
    headers['X-Req'] = '1';
    if (opts.body instanceof Blob || opts.body instanceof FormData) {
      body = opts.body;
    } else {
      headers['Content-Type'] = 'application/json';
      body = opts.body === undefined ? undefined : JSON.stringify(opts.body);
    }
  }

  let res: Response;
  try {
    res = await fetch(BASE + path, {
      method,
      headers,
      body,
      credentials: 'same-origin',
      cache: 'no-store',
      signal: opts.signal,
      keepalive: opts.keepalive,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e;
    throw new ApiError(0, 'network', 'Can’t reach the server. Check your connection, then try again.');
  }

  if (res.status === 401) {
    onUnauthorized();
    throw await toError(res);
  }
  if (!res.ok) throw await toError(res);
  if (res.status === 204) return undefined as T;
  const type = res.headers.get('Content-Type') ?? '';
  return (type.includes('application/json') ? await res.json() : await res.text()) as T;
}

/**
 * Conditional GET for polled resources. Sends `If-None-Match` when `etag` is given and
 * returns `{ data: null }` on 304 (unchanged), else the parsed JSON and the new ETag.
 */
export async function getConditional<T>(
  path: string,
  etag: string | null,
  signal?: AbortSignal,
): Promise<{ data: T | null; etag: string | null }> {
  let res: Response;
  try {
    res = await fetch(BASE + path, {
      headers: etag ? { Accept: 'application/json', 'If-None-Match': etag } : { Accept: 'application/json' },
      credentials: 'same-origin',
      cache: 'no-store',
      signal,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e;
    throw new ApiError(0, 'network', 'Can’t reach the server. Check your connection, then try again.');
  }
  if (res.status === 304) return { data: null, etag };
  if (res.status === 401) onUnauthorized();
  if (!res.ok) throw await toError(res);
  return { data: (await res.json()) as T, etag: res.headers.get('ETag') };
}

export const api = {
  get: <T>(path: string, opts?: RequestOptions) => request<T>('GET', path, opts),
  post: <T>(path: string, body?: unknown, opts?: RequestOptions) =>
    request<T>('POST', path, { ...opts, body }),
  put: <T>(path: string, body?: unknown, opts?: RequestOptions) =>
    request<T>('PUT', path, { ...opts, body }),
  patch: <T>(path: string, body?: unknown, opts?: RequestOptions) =>
    request<T>('PATCH', path, { ...opts, body }),
  del: <T>(path: string, opts?: RequestOptions) => request<T>('DELETE', path, opts),
};
