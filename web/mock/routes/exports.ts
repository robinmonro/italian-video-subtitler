// Exports: POST /api/projects/:id/preview (static JPEG), POST /api/projects/:id/renders,
// GET /api/renders/:rid (advances one state per poll), GET /api/renders/:rid/download (the
// proxy fixture as an attachment), POST /api/projects/:id/corrections (202, nothing runs).
// Shapes follow app/api/renders.py and app/api/captions.py. Any project id works (like
// editor.ts); renders are held per mock session.
//
// Test knobs: `X-Mock-Fail: render` header (or ?fail=1) on POST renders → the render fails;
// MOCK_COST_PCT ≥ 100 → 402 budget_reached.
import { env } from '../env.ts';
import { fail, type Ctx, type Route } from '../types.ts';

const CAPTIONS = new Set(['both', 'it', 'en']);
const ASPECTS = new Set(['source', '9:16', '4:5', '1:1', '16:9']);
const FILLS = new Set(['blur', 'color']);
const STEPS = [0, 0.35, 0.7];

interface MockRender {
  id: string;
  sessionId: string;
  projectId: string;
  key: string;
  polls: number;
  state: 'queued' | 'rendering' | 'done' | 'failed';
  progress: number;
  error: string | null;
  failing: boolean;
}

const renders = new Map<string, MockRender>();
const newId = () => crypto.randomUUID().replace(/-/g, '').slice(0, 22);

// node:fs without @types/node: a non-literal specifier keeps tsc from resolving it.
const FS = 'node:fs/promises';
const files = new Map<string, Promise<Uint8Array>>();
function fixture(name: string): Promise<Uint8Array> {
  let p = files.get(name);
  if (!p) {
    p = (import(/* @vite-ignore */ FS) as Promise<{ readFile(p: URL): Promise<Uint8Array> }>).then((fs) =>
      fs.readFile(new URL(`../fixtures/${name}`, import.meta.url)),
    );
    files.set(name, p);
  }
  return p;
}

function status(r: MockRender, extra: Record<string, unknown> = {}) {
  return {
    id: r.id,
    project_id: r.projectId,
    state: r.state,
    progress: r.state === 'done' ? 1 : r.progress,
    bytes: r.state === 'done' ? 123456 : null,
    error: r.error,
    ...extra,
  };
}

function validExport(e: unknown): e is Record<string, unknown> {
  if (e == null) return true;
  if (typeof e !== 'object' || Array.isArray(e)) return false;
  const x = e as Record<string, unknown>;
  if (x.captions !== undefined && !CAPTIONS.has(String(x.captions))) return false;
  if (x.aspect !== undefined && !ASPECTS.has(String(x.aspect))) return false;
  if (x.fill !== undefined && !FILLS.has(String(x.fill))) return false;
  if (x.fill_color !== undefined && !/^#[0-9a-fA-F]{6}$/.test(String(x.fill_color))) return false;
  if (x.whatsapp !== undefined && typeof x.whatsapp !== 'boolean') return false;
  return true;
}

function own(ctx: Ctx): MockRender | undefined {
  const r = renders.get(ctx.params.rid);
  return r && r.sessionId === ctx.session.id ? r : undefined;
}

const routes: Route[] = [
  {
    method: 'POST',
    path: '/api/projects/:id/preview',
    async handle(ctx) {
      const body = await ctx.json<{ t?: unknown; export?: unknown; style?: unknown }>();
      if (!body || typeof body.t !== 'number' || body.t < 0 || !validExport(body.export)) {
        return fail(422, 'invalid_settings', 'invalid_settings');
      }
      return {
        body: await fixture('poster.jpg'),
        headers: { 'Content-Type': 'image/jpeg', 'Cache-Control': 'no-store' },
      };
    },
  },
  {
    method: 'POST',
    path: '/api/projects/:id/renders',
    async handle(ctx) {
      const body = (await ctx.json<{ export?: unknown }>()) ?? {};
      if (!validExport(body.export)) return fail(422, 'invalid_export', 'invalid_export');
      const key = JSON.stringify(body.export ?? {});
      for (const r of renders.values()) {
        if (r.sessionId === ctx.session.id && r.projectId === ctx.params.id && r.key === key && r.state !== 'failed') {
          return { body: status(r, { reused: true }) };
        }
      }
      if (Number(env('MOCK_COST_PCT') ?? 0) >= 100) return fail(402, 'Budget reached.', 'budget_reached');
      const hdr = ctx.headers['x-mock-fail'];
      const r: MockRender = {
        id: newId(),
        sessionId: ctx.session.id,
        projectId: ctx.params.id,
        key,
        polls: 0,
        state: 'queued',
        progress: 0,
        error: null,
        failing: ctx.query.get('fail') === '1' || (Array.isArray(hdr) ? hdr[0] : hdr) === 'render',
      };
      renders.set(r.id, r);
      return { body: status(r, { reused: false }) };
    },
  },
  {
    method: 'GET',
    path: '/api/renders/:rid',
    handle(ctx) {
      const r = own(ctx);
      if (!r) return fail(404, 'not_found', 'not_found');
      if (r.state === 'queued' || r.state === 'rendering') {
        r.polls++;
        if (r.failing && r.polls >= 2) {
          r.state = 'failed';
          r.error = 'The render failed. Try again.';
        } else if (r.polls >= STEPS.length) {
          r.state = 'done';
        } else {
          r.state = 'rendering';
          r.progress = STEPS[r.polls];
        }
      }
      return { body: status(r), headers: { 'Cache-Control': 'no-store' } };
    },
  },
  {
    method: 'GET',
    path: '/api/renders/:rid/download',
    async handle(ctx) {
      const r = own(ctx);
      if (!r) return fail(404, 'not_found', 'not_found');
      if (r.state !== 'done') return fail(409, 'not_ready', 'not_ready');
      const bytes = await fixture('proxy.mp4');
      return {
        body: bytes,
        headers: {
          'Content-Type': 'video/mp4',
          'Content-Length': String(bytes.length),
          'Content-Disposition': 'attachment; filename="video_subtitled.mp4"',
          'Cache-Control': 'private, no-store',
        },
      };
    },
  },
  {
    method: 'POST',
    path: '/api/projects/:id/corrections',
    handle() {
      return { status: 202, body: { job_id: 1 }, headers: { 'Cache-Control': 'no-store' } };
    },
  },
];

export default routes;
