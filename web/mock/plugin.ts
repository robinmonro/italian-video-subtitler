// Vite plugin: serves /api/* from the in-memory mock when MOCK_API=1.
//   dev:      MOCK_API=1 vite            (no CSP: Vite's dev client injects <style> tags)
//   preview:  MOCK_API=1 vite preview    (production bundle + the §5 security headers)
// Like the real backend, non-GET requests need `X-Req: 1` and a same-origin Origin.
import type { Connect, Plugin } from 'vite';
import { mockEnabled } from './env.ts';
import { routes } from './routes/index.ts';
import { sessionFor } from './state.ts';
import { fail, type Ctx, type Method, type MockReq, type MockRes, type Reply, type Route } from './types.ts';

export const CSP =
  "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; " +
  "media-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; " +
  "frame-ancestors 'none'; form-action 'self'";

interface Compiled {
  route: Route;
  re: RegExp;
  keys: string[];
}

const compiled: Compiled[] = routes.map((route) => {
  const keys: string[] = [];
  const src = route.path
    .split('/')
    .map((seg) => {
      if (!seg.startsWith(':')) return seg.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      keys.push(seg.slice(1));
      return '([^/]+)';
    })
    .join('/');
  return { route, re: new RegExp(`^${src}$`), keys };
});

function header(req: MockReq, name: string): string | undefined {
  const v = req.headers[name];
  return Array.isArray(v) ? v[0] : v;
}

function bodyReader(req: MockReq): () => Promise<Uint8Array> {
  let p: Promise<Uint8Array> | undefined;
  return () =>
    (p ??= new Promise((resolve, reject) => {
      const parts: Uint8Array[] = [];
      req.on('data', (c) => parts.push(c));
      req.on('error', reject);
      req.on('end', () => {
        const out = new Uint8Array(parts.reduce((n, c) => n + c.length, 0));
        let o = 0;
        for (const c of parts) {
          out.set(c, o);
          o += c.length;
        }
        resolve(out);
      });
    }));
}

class BadRequest extends Error {}

function send(res: MockRes, reply: Reply) {
  const status = reply.status ?? (reply.body === undefined ? 204 : 200);
  res.statusCode = status;
  res.setHeader('Cache-Control', 'no-store');
  for (const [k, v] of Object.entries(reply.headers ?? {})) res.setHeader(k, v);
  if (reply.body === undefined || status === 204) return void res.end();
  if (typeof reply.body === 'string' || reply.body instanceof Uint8Array) {
    return void res.end(reply.body);
  }
  res.setHeader('Content-Type', 'application/json');
  res.end(JSON.stringify(reply.body));
}

async function handleApi(req: MockReq, res: MockRes): Promise<void> {
  const url = new URL(req.url ?? '/', 'http://mock.local');
  const method = (req.method ?? 'GET').toUpperCase() as Method;

  if (method !== 'GET') {
    if (header(req, 'x-req') !== '1') return send(res, fail(403, 'Missing X-Req header.', 'csrf'));
    const origin = header(req, 'origin');
    if (origin && origin !== `http://${header(req, 'host')}`) {
      return send(res, fail(403, 'Bad origin.', 'csrf'));
    }
  }

  let params: Record<string, string> = {};
  let match: Route | undefined;
  let pathMatched = false;
  for (const c of compiled) {
    const m = url.pathname.match(c.re);
    if (!m) continue;
    pathMatched = true;
    if (c.route.method !== method) continue;
    match = c.route;
    params = Object.fromEntries(c.keys.map((k, i) => [k, decodeURIComponent(m[i + 1])]));
    break;
  }
  if (!match) {
    return send(res, pathMatched ? fail(405, 'Method not allowed.') : fail(404, 'Not found.'));
  }

  const session = sessionFor(req, res);
  if (!match.public && !session.authed) return send(res, fail(401, 'Sign in to continue.', 'unauthenticated'));

  const raw = bodyReader(req);
  const ctx: Ctx = {
    method,
    path: url.pathname,
    query: url.searchParams,
    params,
    headers: req.headers,
    session,
    raw,
    async json<T>() {
      const bytes = await raw();
      if (bytes.length === 0) return undefined as T;
      try {
        return JSON.parse(new TextDecoder().decode(bytes)) as T;
      } catch {
        throw new BadRequest('Invalid JSON body.');
      }
    },
  };

  try {
    send(res, await match.handle(ctx));
  } catch (e) {
    if (e instanceof BadRequest) return send(res, fail(400, e.message, 'bad_json'));
    console.error('[mock-api]', e);
    send(res, fail(500, 'Mock handler crashed.'));
  }
}

function apiMiddleware(req: MockReq, res: MockRes, next: () => void) {
  if (!(req.url ?? '').startsWith('/api/')) return next();
  void handleApi(req, res);
}

function securityHeaders(withCsp: boolean) {
  return (_req: MockReq, res: MockRes, next: () => void) => {
    if (withCsp) res.setHeader('Content-Security-Policy', CSP);
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('Referrer-Policy', 'no-referrer');
    res.setHeader('Permissions-Policy', 'camera=(), microphone=(), geolocation=()');
    next();
  };
}

const asConnect = (fn: (req: MockReq, res: MockRes, next: () => void) => void) =>
  fn as unknown as Connect.NextHandleFunction;

export function mockApi(): Plugin {
  return {
    name: 'mock-api',
    apply: () => mockEnabled,
    configureServer(server) {
      server.middlewares.use(asConnect(securityHeaders(false)));
      server.middlewares.use(asConnect(apiMiddleware));
    },
    configurePreviewServer(server) {
      server.middlewares.use(asConnect(securityHeaders(true)));
      server.middlewares.use(asConnect(apiMiddleware));
    },
  };
}
