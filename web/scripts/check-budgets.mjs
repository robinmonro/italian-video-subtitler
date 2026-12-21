// Bundle budgets (docs/WEBSITE_PLAN.md §4): gzips the built assets in dist/ and fails when
// the first load or the editor chunk is over budget.
//   npm run build && npm run budgets        (or: node scripts/check-budgets.mjs path/to/dist)
//
// First load = what dist/index.html pulls in: the entry <script>, any modulepreload links and
// their static imports (JS), and the <link rel=stylesheet> files (CSS).
// Editor = the lazily loaded Editor-*.js chunk plus static imports that are not already part
// of the first load, and its CSS.
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { basename, dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';

const KB = 1000; // kB, as in Vite's build report
const BUDGETS = {
  'First-load JS': 35 * KB,
  'First-load CSS': 10 * KB,
  'Editor JS': 40 * KB,
  'Editor CSS': 10 * KB,
};

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const dist = process.argv[2] ?? join(root, 'dist');
const indexHtml = join(dist, 'index.html');
if (!existsSync(indexHtml)) {
  console.error(`check-budgets: ${relative(process.cwd(), indexHtml)} not found; run \`npm run build\` first.`);
  process.exit(2);
}

const gz = new Map();
/** Gzipped size (level 9, like Vite's report) of a dist-relative asset path. */
function gzSize(file) {
  if (!gz.has(file)) gz.set(file, gzipSync(readFileSync(join(dist, file)), { level: 9 }).length);
  return gz.get(file);
}

/** `/assets/x.js` → `assets/x.js` */
const distPath = (url) => url.replace(/^\//, '');

/** Static-import closure of JS chunks (`import … from "./x.js"`, `import "./x.js"`). */
function closure(entries) {
  const seen = new Set();
  const stack = [...entries];
  while (stack.length) {
    const file = stack.pop();
    if (seen.has(file)) continue;
    seen.add(file);
    const src = readFileSync(join(dist, file), 'utf8');
    for (const m of src.matchAll(/(?:\bfrom|\bimport)\s*["'](\.\.?\/[^"']+\.js)["']/g)) {
      stack.push(join(dirname(file), m[1]));
    }
  }
  return seen;
}

const html = readFileSync(indexHtml, 'utf8');
const attr = (tag, name) => tag.match(new RegExp(`\\b${name}=["']([^"']+)["']`))?.[1];
const entryJs = [];
const entryCss = [];
for (const [tag] of html.matchAll(/<(?:script|link)\b[^>]*>/g)) {
  if (tag.startsWith('<script') && attr(tag, 'src')) entryJs.push(distPath(attr(tag, 'src')));
  const rel = attr(tag, 'rel');
  if (rel === 'modulepreload') entryJs.push(distPath(attr(tag, 'href')));
  if (rel === 'stylesheet') entryCss.push(distPath(attr(tag, 'href')));
}
if (entryJs.length === 0) {
  console.error('check-budgets: no entry <script src> found in dist/index.html.');
  process.exit(2);
}
const firstLoad = closure(entryJs);

const assets = readdirSync(join(dist, 'assets'));
const editorJs = assets.filter((f) => /^Editor-[\w-]+\.js$/.test(f)).map((f) => `assets/${f}`);
const editorCss = assets.filter((f) => /^Editor-[\w-]+\.css$/.test(f)).map((f) => `assets/${f}`);
if (editorJs.length !== 1) {
  console.error(`check-budgets: expected one assets/Editor-*.js chunk, found ${editorJs.length}.`);
  process.exit(2);
}
const editor = [...closure(editorJs)].filter((f) => !firstLoad.has(f));

const groups = [
  ['First-load JS', [...firstLoad]],
  ['First-load CSS', entryCss],
  ['Editor JS', editor],
  ['Editor CSS', editorCss],
];

const fmt = (n) => `${(n / KB).toFixed(2)} kB`;
const rows = [];
let failed = false;
for (const [name, files] of groups) {
  const total = files.reduce((n, f) => n + gzSize(f), 0);
  const budget = BUDGETS[name];
  const ok = total <= budget;
  failed ||= !ok;
  rows.push([name, fmt(total), fmt(budget), ok ? 'ok' : `OVER by ${fmt(total - budget)}`]);
  for (const f of files) rows.push([`  ${basename(f)}`, fmt(gzSize(f)), '', '']);
}

const head = ['Bundle (gzip -9)', 'Size', 'Budget', 'Status'];
const widths = head.map((h, i) => Math.max(h.length, ...rows.map((r) => r[i].length)));
const line = (r) => r.map((c, i) => (i === 0 || i === 3 ? c.padEnd(widths[i]) : c.padStart(widths[i]))).join('  ').trimEnd();
console.log(line(head));
console.log(widths.map((w) => '-'.repeat(w)).join('  '));
for (const r of rows) console.log(line(r));

if (failed) {
  console.error('\ncheck-budgets: over budget (docs/WEBSITE_PLAN.md §4 Accessibility and performance).');
  process.exit(1);
}
console.log('\ncheck-budgets: all bundles within budget.');
