// Uploads + projects: /api/uploads*, GET /api/projects, GET/DELETE /api/projects/:id.
// Shapes follow app/api/projects.py. Projects are held per mock session.
//
// Test knobs (query string on POST /api/uploads, or the same-named env var):
//   ?chunk_size=1024       chunk size in bytes (MOCK_CHUNK_SIZE; default 8 MiB)
//   ?fail=transcribing     fail when processing reaches that stage (MOCK_FAIL_AT)
//   ?retryable=0           mark that failure as not retryable
//   ?refuse=402|507        refuse the upload: budget_reached / disk_full (MOCK_COST_PCT ≥ 100 → 402)
// The `X-Mock-Fail: <stage>[;noretry]` header on POST /api/uploads works like ?fail.
// Processing advances one stage per GET /api/projects/:id, so tests are fast.
// POST /api/uploads takes an optional `name` (file name → project `title`, as clean_title()).
// POST /api/projects/:id/retry restarts a retryable failure → 202 {project_id, stage}.
// Mock-only: POST /api/_mock/seed `{set: 'many'}` replaces this session's projects with 9
// cards in mixed states (incl. ready 'stress' + 'single', whose captions are the stress
// fixtures in fixtures/docs.ts). Nothing is seeded unless a test calls it.
import { env } from '../env.ts';
import { STRESS_TITLE } from '../fixtures/docs.ts';
import { fail, type Ctx, type Reply, type Route, type Session } from '../types.ts';

const MB = 1024 * 1024;
const MAX_BYTES = 500 * MB;
const ALLOWED = new Set(['video/mp4', 'video/quicktime', 'video/webm', 'video/x-matroska', 'video/3gpp']);
const CHAIN = ['queued', 'ingesting', 'transcribing', 'translating', 'ready'] as const;
const JOB_OF: Record<string, string> = {
  queued: 'ingest',
  ingesting: 'ingest',
  transcribing: 'transcribe',
  translating: 'translate',
  ready: 'translate',
};
const FAIL_MESSAGE: Record<string, string> = {
  queued: 'We couldn’t read this video file. Try exporting it again as MP4.',
  ingesting: 'We couldn’t read this video file. Try exporting it again as MP4.',
  transcribing: 'The transcription service didn’t respond. This is usually temporary, so try again.',
  translating: 'The translation service didn’t respond. This is usually temporary, so try again.',
};

interface Upload {
  id: string;
  projectId: string;
  size: number;
  chunkSize: number;
  nChunks: number;
  received: Set<number>;
}

export interface MockProject {
  id: string;
  title: string;
  status: string;
  created_at: number;
  expires_at: number;
  w: number | null;
  h: number | null;
  duration: number | null;
  fps: number | null;
  hdr: boolean;
  error: string | null;
  retryable?: boolean;
  job: { kind: string; state: string; progress: number; error: string | null } | null;
  upload: Upload | null;
  renders: unknown[];
  failAt: string | null;
  failRetryable: boolean;
}

const bySession = new Map<string, Map<string, MockProject>>();
const uploads = new Map<string, { sessionId: string; upload: Upload }>();

function projectsOf(session: Session): Map<string, MockProject> {
  let m = bySession.get(session.id);
  if (!m) bySession.set(session.id, (m = new Map()));
  return m;
}

/** Look up a project owned by this session (for other mock route files). */
export function findProject(session: Session, id: string): MockProject | undefined {
  return projectsOf(session).get(id);
}

const newId = () => crypto.randomUUID().replace(/-/g, '').slice(0, 22);
const now = () => Date.now() / 1000;

/** app/api/projects.py clean_title(): no extension, control chars or slashes; ≤ 80 chars. */
function cleanTitle(name: unknown): string {
  let text = (typeof name === 'string' ? name : '').replace(/[\x00-\x1f\x7f-\x9f/\\]+/g, ' ');
  text = text.split(/\s+/).filter(Boolean).join(' ');
  const dot = text.lastIndexOf('.');
  if (dot !== -1) {
    const stem = text.slice(0, dot).trim();
    const ext = text.slice(dot + 1);
    if (stem && ext.length > 0 && ext.length <= 5 && /^[\p{L}\p{N}]+$/u.test(ext)) text = stem;
  }
  return text.slice(0, 80).trim();
}

const retryableOf = (p: MockProject) => p.status === 'failed' && p.failRetryable;

function header(ctx: Ctx, name: string): string | undefined {
  const v = ctx.headers[name];
  return Array.isArray(v) ? v[0] : v;
}

function toJson(p: MockProject) {
  return {
    id: p.id,
    title: p.title,
    status: p.status,
    created_at: p.created_at,
    expires_at: p.expires_at,
    w: p.w,
    h: p.h,
    duration: p.duration,
    fps: p.fps,
    hdr: p.hdr,
    error: p.error,
    retryable: retryableOf(p),
    job: p.job,
    upload: p.upload
      ? { upload_id: p.upload.id, n_chunks: p.upload.nChunks, chunk_size: p.upload.chunkSize, size: p.upload.size }
      : null,
    renders: p.renders,
  };
}

function setStage(p: MockProject, status: string) {
  if (p.failAt === status) {
    p.status = 'failed';
    p.error = FAIL_MESSAGE[status] ?? 'Processing failed. Try again.';
    p.job = { kind: JOB_OF[status] ?? 'ingest', state: 'failed', progress: 0, error: p.error };
    return;
  }
  p.status = status;
  if (status === 'ingesting' || status === 'transcribing') {
    p.w = 1080;
    p.h = 1920;
    p.fps = 30;
    p.duration ??= 42.5;
  }
  const done = status === 'ready';
  p.job = {
    kind: JOB_OF[status],
    state: status === 'queued' ? 'queued' : done ? 'done' : 'running',
    progress: status === 'queued' ? 0 : done ? 1 : 0.4,
    error: null,
  };
}

/** One step along the processing chain per poll. */
function advance(p: MockProject) {
  const i = CHAIN.indexOf(p.status as (typeof CHAIN)[number]);
  if (i >= 0 && i < CHAIN.length - 1) setStage(p, CHAIN[i + 1]);
}

function etagOf(s: string): string {
  let h = 0x811c9dc5; // FNV-1a
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 0x01000193);
  return `"${(h >>> 0).toString(16)}-${s.length}"`;
}

function getUpload(ctx: Ctx): Upload | null {
  const u = uploads.get(ctx.params.id);
  return u && u.sessionId === ctx.session.id ? u.upload : null;
}

const POSTER =
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 90 160"><defs><linearGradient id="g" x2="0" y2="1">' +
  '<stop offset="0" stop-color="#142d78"/><stop offset="1" stop-color="#8c0a14"/></linearGradient></defs>' +
  '<rect width="90" height="160" fill="url(#g)"/><path d="M35 62v36l30-18z" fill="#fff" opacity=".8"/></svg>';


/** The E2E suite's default editor id: always ready but never stored, so it isn't listed (the
 *  videos list stays empty) and can't be deleted. Its media are the shared 10 s fixtures. */
function demoProject(): MockProject {
  const t = now();
  return {
    id: 'demo',
    title: 'ciao-roma', // clean_title('ciao-roma.mp4')
    status: 'ready',
    created_at: t - 600,
    expires_at: t - 600 + 7 * 24 * 3600,
    w: 360,
    h: 640,
    duration: 10,
    fps: 25,
    hdr: false,
    error: null,
    job: { kind: 'translate', state: 'done', progress: 1, error: null },
    upload: null,
    renders: [],
    failAt: null,
    failRetryable: false,
  };
}

/** Ready-made projects for POST /api/_mock/seed (the videos-list stress state). */
function seedMany(): MockProject[] {
  const t = now();
  const base = (id: string, title: string, ageMin: number): MockProject => ({
    id,
    title,
    status: 'ready',
    created_at: t - ageMin * 60,
    expires_at: t - ageMin * 60 + 7 * 24 * 3600,
    w: 1080,
    h: 1920,
    duration: null,
    fps: 30,
    hdr: false,
    error: null,
    job: null,
    upload: null,
    renders: [],
    failAt: null,
    failRetryable: true,
  });
  const job = (kind: string, state: string, progress: number, error: string | null = null) => ({
    kind,
    state,
    progress,
    error,
  });
  const failed = (p: MockProject, stage: string, retryable: boolean): MockProject => {
    const error = FAIL_MESSAGE[stage];
    return { ...p, status: 'failed', error, failRetryable: retryable, job: job(JOB_OF[stage], 'failed', 0, error) };
  };
  return [
    { ...base('seed-uploading', 'Lezione di cucina parte 2', 1), status: 'uploading', w: null, h: null },
    { ...base('seed-queued', 'Aperitivo sul terrazzo', 2), status: 'queued', w: null, h: null, job: job('ingest', 'queued', 0) },
    { ...base('seed-transcribing', STRESS_TITLE, 4), status: 'transcribing', duration: 95, job: job('transcribe', 'running', 0.4) },
    { ...base('seed-translating', 'Mercato di Porta Palazzo', 7), status: 'translating', duration: 61.2, job: job('translate', 'running', 0.4) },
    { ...base('stress', STRESS_TITLE, 30), duration: 174.5 },
    { ...base('single', 'Ciao', 45), duration: 3.2 },
    failed({ ...base('seed-failed', 'Telefonata con zia Carla', 60), duration: 42.5 }, 'transcribing', true),
    failed({ ...base('seed-failed-hard', '', 90), w: null, h: null }, 'ingesting', false),
    // Created ~6.99 days ago: "expires in 20 min".
    { ...base('seed-expiring', 'Gita a Bologna', 7 * 24 * 60 - 20), duration: 179 },
  ];
}

const routes: Route[] = [
  {
    method: 'GET',
    path: '/api/projects',
    handle({ session }) {
      const list = [...projectsOf(session).values()]
        .sort((a, b) => b.created_at - a.created_at)
        .map((p) => ({
          id: p.id,
          title: p.title,
          status: p.status,
          created_at: p.created_at,
          expires_at: p.expires_at,
          duration: p.duration,
          retryable: retryableOf(p),
          thumbnail: p.w ? `/api/projects/${p.id}/poster.jpg` : null,
        }));
      return { body: { projects: list } };
    },
  },
  {
    method: 'POST',
    path: '/api/uploads',
    async handle(ctx) {
      const body = await ctx.json<{ size?: unknown; type?: unknown; name?: unknown }>();
      const size = typeof body?.size === 'number' && Number.isInteger(body.size) ? body.size : 0;
      const type = typeof body?.type === 'string' ? body.type : '';
      if (size < 1) return fail(422, 'Invalid size.', 'invalid_body');
      if (size > MAX_BYTES) return fail(413, 'File too large.', 'too_large');
      if (!ALLOWED.has(type)) return fail(415, 'Unsupported type.', 'unsupported_type');
      const refuse = ctx.query.get('refuse');
      if (refuse === '402' || Number(env('MOCK_COST_PCT') ?? 0) >= 100) {
        return fail(402, 'Budget reached.', 'budget_reached');
      }
      if (refuse === '507') return fail(507, 'Disk full.', 'disk_full');

      const chunkSize = Number(ctx.query.get('chunk_size') ?? env('MOCK_CHUNK_SIZE') ?? 8 * MB);
      if (!Number.isInteger(chunkSize) || chunkSize < 1) return fail(422, 'Bad chunk_size.', 'invalid_body');
      const [hdrStage, hdrFlag] = (header(ctx, 'x-mock-fail') ?? '').split(';');
      const failAt = ctx.query.get('fail') ?? (hdrStage || env('MOCK_FAIL_AT') || null);
      const failRetryable = ctx.query.get('retryable') !== '0' && hdrFlag !== 'noretry';

      const t = now();
      const upload: Upload = {
        id: newId(),
        projectId: newId(),
        size,
        chunkSize,
        nChunks: Math.ceil(size / chunkSize),
        received: new Set(),
      };
      const p: MockProject = {
        id: upload.projectId,
        title: cleanTitle(body?.name),
        status: 'uploading',
        created_at: t,
        expires_at: t + 7 * 24 * 3600,
        w: null,
        h: null,
        duration: null,
        fps: null,
        hdr: false,
        error: null,
        job: null,
        upload,
        renders: [],
        failAt,
        failRetryable,
      };
      projectsOf(ctx.session).set(p.id, p);
      uploads.set(upload.id, { sessionId: ctx.session.id, upload });
      return {
        status: 201,
        body: { upload_id: upload.id, project_id: p.id, chunk_size: chunkSize },
      };
    },
  },
  {
    method: 'PUT',
    path: '/api/uploads/:id/chunks/:n',
    async handle(ctx) {
      const u = getUpload(ctx);
      if (!u) return fail(404, 'Not found.', 'not_found');
      const n = Number(ctx.params.n);
      if (!Number.isInteger(n) || n < 0 || n >= u.nChunks) return fail(400, 'Bad chunk index.', 'bad_chunk_index');
      const data = await ctx.raw();
      if (data.length > u.chunkSize) return fail(413, 'Chunk too large.', 'chunk_too_large');
      const expected = n === u.nChunks - 1 ? u.size - n * u.chunkSize : u.chunkSize;
      if (data.length !== expected) return fail(400, 'Bad chunk size.', 'bad_chunk_size');
      u.received.add(n);
      return { status: 204 };
    },
  },
  {
    method: 'GET',
    path: '/api/uploads/:id',
    handle(ctx) {
      const u = getUpload(ctx);
      if (!u) return fail(404, 'Not found.', 'not_found');
      return {
        body: {
          upload_id: u.id,
          project_id: u.projectId,
          size: u.size,
          chunk_size: u.chunkSize,
          n_chunks: u.nChunks,
          received: [...u.received].sort((a, b) => a - b),
        },
      };
    },
  },
  {
    method: 'POST',
    path: '/api/uploads/:id/complete',
    handle(ctx) {
      const u = getUpload(ctx);
      const p = u && findProject(ctx.session, u.projectId);
      if (!u || !p) return fail(404, 'Not found.', 'not_found');
      const missing = [...Array(u.nChunks).keys()].filter((n) => !u.received.has(n));
      if (missing.length) {
        return { status: 409, body: { error: 'missing_chunks', code: 'missing_chunks', missing } };
      }
      uploads.delete(u.id);
      p.upload = null;
      setStage(p, 'queued');
      return { body: { project_id: p.id, status: p.status } };
    },
  },
  {
    method: 'GET',
    path: '/api/projects/:id',
    handle(ctx) {
      const p = findProject(ctx.session, ctx.params.id) ?? (ctx.params.id === 'demo' ? demoProject() : undefined);
      if (!p) return fail(404, 'Not found.', 'not_found');
      advance(p);
      const body = JSON.stringify(toJson(p));
      const etag = etagOf(body);
      const headers = { ETag: etag, 'Content-Type': 'application/json' };
      const inm = header(ctx, 'if-none-match') ?? '';
      if (inm.split(',').some((t) => t.trim().replace(/^W\//, '') === etag)) {
        return { status: 304, headers };
      }
      return { status: 200, body, headers } satisfies Reply;
    },
  },
  {
    method: 'DELETE',
    path: '/api/projects/:id',
    handle(ctx) {
      const p = findProject(ctx.session, ctx.params.id);
      if (!p) return fail(404, 'Not found.', 'not_found');
      if (p.upload) uploads.delete(p.upload.id);
      projectsOf(ctx.session).delete(p.id);
      return { status: 204 };
    },
  },
  {
    method: 'POST',
    path: '/api/projects/:id/retry',
    handle(ctx) {
      const p = findProject(ctx.session, ctx.params.id);
      if (!p) return fail(404, 'Not found.', 'not_found');
      if (p.status !== 'failed' || !p.failRetryable) return fail(409, 'Not retryable.', 'not_retryable');
      const at = p.failAt ?? 'queued';
      p.failAt = null;
      p.error = null;
      setStage(p, at === 'ingesting' ? 'queued' : at);
      return { status: 202, body: { project_id: p.id, stage: JOB_OF[p.status] ?? 'ingest' } };
    },
  },
  {
    method: 'GET',
    path: '/api/projects/:id/poster.jpg',
    handle(ctx) {
      if (!findProject(ctx.session, ctx.params.id)) return fail(404, 'Not found.', 'not_found');
      return { body: POSTER, headers: { 'Content-Type': 'image/svg+xml' } };
    },
  },
  {
    method: 'POST',
    path: '/api/_mock/seed',
    async handle(ctx) {
      const body = await ctx.json<{ set?: unknown }>();
      if (body?.set !== 'many') return fail(422, "Unknown seed set (try 'many').", 'invalid_body');
      const m = projectsOf(ctx.session);
      m.clear();
      for (const p of seedMany()) m.set(p.id, p);
      return { body: { projects: [...m.keys()] } };
    },
  },
];

export default routes;
