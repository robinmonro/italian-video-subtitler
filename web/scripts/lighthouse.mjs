// Lighthouse mobile gate (docs/WEBSITE_PLAN.md §4: score ≥ 95), run in CI after `npm run build`.
//   node scripts/lighthouse.mjs           (LH_DIST=other/dist, LH_PORT=4188 to override)
//
// Serves dist/ with `vite preview` + the mock API (MOCK_API=1, so the real CSP applies),
// signs in through the mock API, then runs Lighthouse CI (pinned, fetched with npx; not a
// package.json dependency) on the login page and, with the session cookie, on My videos.
// Fails unless performance, accessibility and best-practices are all ≥ 0.95.
// Reports go to .lighthouseci/ (HTML + JSON per run).
import { spawn, spawnSync } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const LHCI = '@lhci/cli@0.18.0';
const PORT = Number(process.env.LH_PORT ?? 4188);
const ORIGIN = `http://127.0.0.1:${PORT}`;
const MIN = 0.95;

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const tmp = mkdtempSync(join(tmpdir(), 'lhci-'));

const server = spawn(
  'npx',
  [
    'vite', 'preview', '--host', '127.0.0.1', '--port', String(PORT), '--strictPort',
    '--bypass-lock', // Vite allows one preview per project; Playwright's may be running too
    ...(process.env.LH_DIST ? ['--outDir', process.env.LH_DIST] : []), // default dist/
  ],
  { cwd: root, env: { ...process.env, MOCK_API: '1' }, stdio: ['ignore', 'inherit', 'inherit'], detached: true },
);
let exitCode = 1;
let serverExit = null;
server.on('exit', (code) => (serverExit = code ?? 1));
try {
  await waitFor(`${ORIGIN}/`);
  const cookie = await signIn();

  const settings = {
    // GitHub's Ubuntu runners restrict unprivileged user namespaces (Chrome's sandbox).
    ...(process.env.CI ? { chromeFlags: '--no-sandbox' } : {}),
  };
  collect('login', `${ORIGIN}/#/login`, settings, false);
  collect('videos', `${ORIGIN}/#/videos`, { ...settings, extraHeaders: { Cookie: cookie } }, true);

  const assertRc = writeRc('assert', {
    assert: {
      assertions: {
        'categories:performance': ['error', { minScore: MIN }],
        'categories:accessibility': ['error', { minScore: MIN }],
        'categories:best-practices': ['error', { minScore: MIN }],
      },
    },
  });
  const assertOk = lhci(['assert', `--config=${assertRc}`]);
  lhci(['upload', '--target=filesystem', '--outputDir=.lighthouseci/reports']);
  exitCode = assertOk ? 0 : 1;
} catch (e) {
  console.error(`lighthouse: ${e instanceof Error ? e.message : e}`);
} finally {
  try {
    process.kill(-server.pid, 'SIGTERM'); // the whole npx → vite process group
  } catch {
    /* already gone */
  }
  rmSync(tmp, { recursive: true, force: true });
}
process.exit(exitCode);

function writeRc(name, ci) {
  const file = join(tmp, `${name}.json`);
  writeFileSync(file, JSON.stringify({ ci }));
  return file;
}

function collect(name, url, settings, additive) {
  const rc = writeRc(name, { collect: { url: [url], numberOfRuns: 3, settings } });
  if (!lhci(['collect', `--config=${rc}`, ...(additive ? ['--additive'] : [])])) {
    throw new Error(`collect failed for ${url}`);
  }
}

function lhci(args) {
  const r = spawnSync('npx', ['--yes', LHCI, ...args], { cwd: root, stdio: 'inherit' });
  return r.status === 0;
}

async function waitFor(url, ms = 30_000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (serverExit !== null) throw new Error(`vite preview exited (${serverExit})`);
    try {
      if ((await fetch(url)).ok) return;
    } catch {
      /* not up yet */
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`${url} did not respond within ${ms / 1000} s`);
}

/** Log in and set a display name via the mock API; returns the `mock_sid=…` cookie. */
async function signIn() {
  const headers = { 'Content-Type': 'application/json', 'X-Req': '1' };
  const login = await fetch(`${ORIGIN}/api/login`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ password: process.env.MOCK_PASSWORD ?? 'test' }),
  });
  const cookie = login.headers.get('set-cookie')?.split(';')[0];
  if (login.status !== 204 || !cookie) throw new Error(`mock login failed (${login.status})`);
  const me = await fetch(`${ORIGIN}/api/me`, {
    method: 'PUT',
    headers: { ...headers, Cookie: cookie },
    body: JSON.stringify({ name: 'Lighthouse' }),
  });
  if (!me.ok) throw new Error(`PUT /api/me failed (${me.status})`);
  return cookie;
}
