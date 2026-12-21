// Editor playback + captions: GET/PUT /api/projects/:id/captions (version, ETag "v{n}",
// If-Match → 428/409 like app/api/captions.py), POST retranslate (deterministic fake:
// "Retranslated: <source line>"), proxy.mp4 (Range), poster.jpg, peaks.json.
// Any project id gets the sample doc in fixtures/captions.json, except the stress fixtures
// 'stress' (60 blocks, 6 speakers) and 'single' (1 block) from fixtures/docs.ts; per session,
// so parallel tests don't see each other's saves. Media are tiny synthetic fixtures (testsrc2 + sine).
// PUT checks each block's `it` markup (422 bad_markup {block_id, message}, like the backend).
// Test knob: POST /api/_mock/projects/:id/captions/bump `{it?}` = a save from another device
// (version + 1; `it` replaces the first block's Italian text) → the next PUT gets a 409.
import { captionDocFor } from '../fixtures/docs.ts';
import { MarkupError, parseIt } from '../../src/lib/markup.ts';
import { fail, type Ctx, type Reply, type Route } from '../types.ts';

type Doc = Record<string, unknown> & { version: number };

const docs = new Map<string, Doc>();
const key = (ctx: Ctx) => `${ctx.session.id}:${ctx.params.id}`;

function docFor(ctx: Ctx): Doc {
  let d = docs.get(key(ctx));
  if (!d) docs.set(key(ctx), (d = captionDocFor(ctx.params.id)));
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
      for (const b of body.blocks as { id?: unknown; it?: unknown }[]) {
        try {
          parseIt(typeof b?.it === 'string' ? b.it : '', String(b?.id));
        } catch (e) {
          if (!(e instanceof MarkupError)) throw e;
          return { status: 422, body: { error: 'bad_markup', code: 'bad_markup', block_id: b?.id, message: e.message } };
        }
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
    method: 'POST',
    path: '/api/_mock/projects/:id/captions/bump',
    async handle(ctx) {
      const d = structuredClone(docFor(ctx));
      const body = await ctx.json<{ it?: unknown }>();
      const blocks = d.blocks as { it: string }[];
      if (typeof body?.it === 'string' && blocks[0]) blocks[0].it = body.it;
      d.version += 1;
      docs.set(key(ctx), d);
      return { body: { version: d.version }, headers: { ETag: etag(d.version) } };
    },
  },
  {
    // Like app/api/captions.py: translates the *saved* doc, writes the other-language line,
    // bumps the version when anything changed, returns the updated blocks.
    method: 'POST',
    path: '/api/projects/:id/retranslate',
    async handle(ctx) {
      const body = await ctx.json<{ block_ids?: unknown }>();
      const ids = body?.block_ids;
      if (!Array.isArray(ids) || !ids.length || ids.length > 200 || !ids.every((x) => typeof x === 'string')) {
        return { status: 422, body: { error: 'invalid_request', code: 'invalid_request' } };
      }
      const d = docFor(ctx);
      type B = { id: string; lang?: string; it: string; en: string };
      const updated: B[] = [];
      for (const b of d.blocks as B[]) {
        if (!ids.includes(b.id)) continue;
        const src = b.lang === 'en' ? 'en' : 'it';
        const text = b[src].replace(/[{}+]/g, '').trim();
        if (!text) continue;
        b[src === 'it' ? 'en' : 'it'] = `Retranslated: ${text}`;
        updated.push(structuredClone(b));
      }
      if (updated.length) d.version += 1;
      const found = new Set(updated.map((b) => b.id));
      return {
        body: { version: d.version, blocks: updated, missing: ids.filter((x) => !found.has(x)).sort() },
        headers: { ETag: etag(d.version) },
      };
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
