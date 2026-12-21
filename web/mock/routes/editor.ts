// Editor playback + captions: GET/PUT /api/projects/:id/captions (version, ETag "v{n}",
// If-Match → 428/409 like app/api/captions.py), proxy.mp4 (Range), poster.jpg, peaks.json.
// Any project id gets the sample doc in fixtures/captions.json (per session, so parallel
// tests don't see each other's saves). Media are tiny synthetic fixtures (testsrc2 + sine).
import sample from '../fixtures/captions.json' with { type: 'json' };
import { fail, type Ctx, type Reply, type Route } from '../types.ts';

type Doc = Record<string, unknown> & { version: number };

const docs = new Map<string, Doc>();
const key = (ctx: Ctx) => `${ctx.session.id}:${ctx.params.id}`;

function docFor(ctx: Ctx): Doc {
  let d = docs.get(key(ctx));
  if (!d) docs.set(key(ctx), (d = structuredClone(sample) as Doc));
  return d;
}

const etag = (v: number) => `"v${v}"`;
const IF_MATCH_RE = /^(?:W\/)?"?v?(\d{1,12})"?$/;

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

/** Serve bytes honouring a single `Range: bytes=a-b` (WebKit needs 206 for video). */
function ranged(ctx: Ctx, bytes: Uint8Array, type: string): Reply {
  const size = bytes.length;
  const base = { 'Content-Type': type, 'Accept-Ranges': 'bytes' };
  const raw = ctx.headers.range;
  const range = Array.isArray(raw) ? raw[0] : raw;
  const m = range?.match(/^bytes=(\d*)-(\d*)$/);
  if (!m || (!m[1] && !m[2])) return { body: bytes, headers: { ...base, 'Content-Length': String(size) } };
  let start: number;
  let end: number;
  if (m[1]) {
    start = Number(m[1]);
    end = m[2] ? Math.min(Number(m[2]), size - 1) : size - 1;
  } else {
    start = Math.max(0, size - Number(m[2]));
    end = size - 1;
  }
  if (start >= size || start > end) {
    return { status: 416, body: '', headers: { 'Content-Range': `bytes */${size}` } };
  }
  return {
    status: 206,
    body: bytes.subarray(start, end + 1),
    headers: { ...base, 'Content-Range': `bytes ${start}-${end}/${size}`, 'Content-Length': String(end - start + 1) },
  };
}

/** Synthetic waveform in app/media.py peaks() shape: 50 buckets/s, 0..255. */
function peaks(seconds = 10, rate = 50) {
  const out: number[] = [];
  for (let i = 0; i < seconds * rate; i++) {
    const t = i / rate;
    const env = Math.abs(Math.sin(t * 1.7)) * 0.7 + Math.abs(Math.sin(t * 7.3)) * 0.3;
    out.push(Math.round(255 * env));
  }
  return { rate, peaks: out };
}

const routes: Route[] = [
  {
    method: 'GET',
    path: '/api/projects/:id/captions',
    handle(ctx) {
      const d = docFor(ctx);
      return { body: d, headers: { ETag: etag(d.version) } };
    },
  },
  {
    method: 'PUT',
    path: '/api/projects/:id/captions',
    async handle(ctx) {
      const d = docFor(ctx);
      const raw = ctx.headers['if-match'];
      const ifMatch = Array.isArray(raw) ? raw[0] : raw;
      if (ifMatch === undefined) return fail(428, 'if_match_required', 'if_match_required');
      const body = await ctx.json<Record<string, unknown>>();
      if (!body || typeof body !== 'object' || !Array.isArray(body.blocks)) {
        return { status: 422, body: { error: 'invalid_doc', code: 'invalid_doc', detail: 'blocks must be a list' } };
      }
      const m = ifMatch.trim().match(IF_MATCH_RE);
      if (!m || Number(m[1]) !== d.version) {
        return {
          status: 409,
          body: { error: 'version_conflict', code: 'version_conflict', doc: d },
          headers: { ETag: etag(d.version) },
        };
      }
      const version = d.version + 1;
      docs.set(key(ctx), { ...structuredClone(body), version });
      return { body: { version }, headers: { ETag: etag(version) } };
    },
  },
  {
    method: 'GET',
    path: '/api/projects/:id/proxy.mp4',
    async handle(ctx) {
      return ranged(ctx, await fixture('proxy.mp4'), 'video/mp4');
    },
  },
  {
    method: 'GET',
    path: '/api/projects/:id/poster.jpg',
    async handle() {
      return { body: await fixture('poster.jpg'), headers: { 'Content-Type': 'image/jpeg' } };
    },
  },
  {
    method: 'GET',
    path: '/api/projects/:id/peaks.json',
    handle() {
      return { body: peaks() };
    },
  },
];

export default routes;
