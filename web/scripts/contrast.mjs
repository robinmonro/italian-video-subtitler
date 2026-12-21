// Parse the colour tokens out of web/src/app.css (light :root + dark media block), convert OKLCH
// to sRGB, and print WCAG contrast ratios for the pairs that matter.
// Usage: npm run contrast  (or node scripts/contrast.mjs [path/to/app.css]). Run after any colour token change.
import { readFileSync } from 'node:fs';

const css = readFileSync(process.argv[2] ?? new URL("../src/app.css", import.meta.url), "utf8");

function block(src, startRe) {
  const i = src.search(startRe);
  if (i < 0) throw new Error('block not found ' + startRe);
  let depth = 0, j = src.indexOf('{', i);
  const s = j;
  for (; j < src.length; j++) {
    if (src[j] === '{') depth++;
    else if (src[j] === '}' && --depth === 0) break;
  }
  return src.slice(s + 1, j);
}
function decls(text) {
  const out = {};
  const clean = text.replace(/\/\*[\s\S]*?\*\//g, '');
  for (const m of clean.matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)) out[m[1]] = m[2].trim().replace(/\s+/g, ' ');
  return out;
}
const rootLight = decls(block(css, /^:root\s*\{/m));
const darkBlock = block(css, /@media \(prefers-color-scheme: dark\)/);
const rootDark = { ...rootLight, ...decls(block(darkBlock, /:root/)) };

// ---- colour maths ----
const toLin = (c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const toGam = (c) => (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055);
function oklabToLinSrgb(L, a, b) {
  const l_ = L + 0.3963377774 * a + 0.2158037573 * b;
  const m_ = L - 0.1055613458 * a - 0.0638541728 * b;
  const s_ = L - 0.0894841775 * a - 1.291485548 * b;
  const l = l_ ** 3, m = m_ ** 3, s = s_ ** 3;
  return [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];
}
function linSrgbToOklab(r, g, b) {
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
  ];
}
const oklchToRgb = ([L, C, H]) => {
  const h = (H * Math.PI) / 180;
  const lin = oklabToLinSrgb(L, C * Math.cos(h), C * Math.sin(h));
  return lin.map((c) => Math.min(1, Math.max(0, toGam(c))));
};
const rgbToOklch = (rgb) => {
  const [L, a, b] = linSrgbToOklab(...rgb.map(toLin));
  const C = Math.hypot(a, b);
  let H = (Math.atan2(b, a) * 180) / Math.PI;
  if (H < 0) H += 360;
  return [L, C, H];
};
const lum = (rgb) => { const [r, g, b] = rgb.map(toLin); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const hex = (rgb) => '#' + rgb.map((c) => Math.round(c * 255).toString(16).padStart(2, '0')).join('');

// ---- resolve a token value to {rgb, alpha} ----
function resolve(v, vars, depth = 0) {
  if (depth > 10) throw new Error('loop ' + v);
  v = v.trim();
  let m;
  if ((m = v.match(/^var\((--[\w-]+)\)$/))) return resolve(vars[m[1]], vars, depth + 1);
  if (v === 'transparent') return { rgb: [0, 0, 0], alpha: 0, lch: [0, 0, 0] };
  if ((m = v.match(/^oklch\(\s*([\d.]+)(%?)\s+([\d.]+)\s+([\d.]+)\s*(?:\/\s*([\d.]+)(%?))?\s*\)$/))) {
    const L = m[2] ? +m[1] / 100 : +m[1];
    const lch = [L, +m[3], +m[4]];
    const alpha = m[5] === undefined ? 1 : m[6] ? +m[5] / 100 : +m[5];
    return { rgb: oklchToRgb(lch), alpha, lch };
  }
  if ((m = v.match(/^#([0-9a-f]{6})$/i))) {
    const rgb = [0, 2, 4].map((i) => parseInt(m[1].slice(i, i + 2), 16) / 255);
    return { rgb, alpha: 1, lch: rgbToOklch(rgb) };
  }
  if ((m = v.match(/^color-mix\(in oklch,\s*(.+?)\s+([\d.]+)%,\s*(.+?)\s*\)$/))) {
    const p = +m[2] / 100;
    const A = resolve(m[1], vars, depth + 1), B = resolve(m[3], vars, depth + 1);
    if (B.alpha === 0) return { ...A, alpha: A.alpha * p }; // mixing with transparent: alpha only
    let h1 = A.lch[2], h2 = B.lch[2];
    if (A.lch[1] < 1e-4) h1 = h2; if (B.lch[1] < 1e-4) h2 = h1; // powerless hue
    let d = h2 - h1; if (d > 180) d -= 360; if (d < -180) d += 360;
    const lch = [A.lch[0] * p + B.lch[0] * (1 - p), A.lch[1] * p + B.lch[1] * (1 - p), (h1 + d * (1 - p) + 360) % 360];
    return { rgb: oklchToRgb(lch), alpha: 1, lch };
  }
  if ((m = v.match(/^color-mix\(in oklab,\s*(.+?)\s+([\d.]+)%,\s*(.+?)\s*\)$/))) {
    const p = +m[2] / 100;
    const A = resolve(m[1], vars, depth + 1), B = resolve(m[3], vars, depth + 1);
    const lab = (x) => { const h = (x.lch[2] * Math.PI) / 180; return [x.lch[0], x.lch[1] * Math.cos(h), x.lch[1] * Math.sin(h)]; };
    const a = lab(A), b = lab(B);
    const [L, aa, bb] = a.map((c, i) => c * p + b[i] * (1 - p));
    const lch = [L, Math.hypot(aa, bb), ((Math.atan2(bb, aa) * 180) / Math.PI + 360) % 360];
    return { rgb: oklchToRgb(lch), alpha: 1, lch };
  }
  throw new Error('cannot parse ' + v);
}
const over = (fg, bg) => fg.rgb.map((c, i) => c * fg.alpha + bg[i] * (1 - fg.alpha));

function report(name, vars) {
  const c = (t) => resolve(`var(${t})`, vars);
  const solid = (t, on) => { const x = c(t); return x.alpha < 1 ? over(x, solid(on ?? '--bg')) : x.rgb; };
  console.log(`\n## ${name}\n`);
  console.log('| token | value | sRGB |');
  console.log('|---|---|---|');
  for (const t of ['--bg', '--surface', '--surface-2', '--surface-3', '--border-subtle', '--border', '--border-strong', '--text', '--text-muted', '--text-subtle', '--accent', '--accent-hover', '--accent-soft', '--accent-contrast', '--focus', '--ok', '--warn', '--danger', '--on-status', '--stage', '--on-stage', '--fill-1', '--fill-2', '--ok-soft', '--warn-soft', '--danger-soft']) {
    if (!vars[t]) continue;
    console.log(`| ${t} | \`${vars[t]}\` | ${hex(solid(t))} |`);
  }
  const rows = [];
  const pair = (fg, bg, min, note = '') => {
    const r = ratio(solid(fg, bg), solid(bg));
    rows.push(`| ${fg} on ${bg} | ${r.toFixed(2)} | ${min} | ${r >= min ? 'ok' : '**FAIL**'} ${note}|`);
  };
  const surfaces = ['--bg', '--surface', '--surface-2', '--surface-3'];
  for (const s of surfaces) { pair('--text', s, 4.5); pair('--text-muted', s, 4.5); }
  for (const s of ['--bg', '--surface', '--surface-3']) pair('--text-subtle', s, 4.5);
  for (const s of surfaces) pair('--border-strong', s, 3);
  for (const s of surfaces) pair('--focus', s, 3);
  pair('--accent-contrast', '--accent', 4.5);
  pair('--accent-contrast', '--accent-hover', 4.5);
  for (const s of ['--bg', '--surface', '--surface-3', '--accent-soft']) pair('--accent', s, 4.5);
  pair('--text', '--accent-soft', 4.5);
  for (const t of ['--ok', '--warn', '--danger']) for (const s of ['--bg', '--surface', '--surface-2']) pair(t, s, 4.5);
  pair('--on-status', '--ok', 4.5); pair('--on-status', '--danger', 4.5);
  pair('--on-stage', '--stage', 4.5);
  for (const f of ['--fill-1', '--fill-2']) { pair('--text', f, 4.5); pair('--text-muted', f, 4.5); }
  pair('--ok', '--ok-soft', 4.5); pair('--warn', '--warn-soft', 4.5); pair('--danger', '--danger-soft', 4.5);
  pair('--on-status', '--danger', 4.5, '(danger button) ');
  pair('--bg', '--text', 4.5, '(toast) ');
  console.log('\n| pair | ratio | min | |');
  console.log('|---|---|---|---|');
  rows.forEach((r) => console.log(r));
  const fails = rows.filter((r) => r.includes('FAIL')).length;
  console.log(`\n${fails} failing pairs`);
  return fails;
}

const f = report('Light', rootLight) + report('Dark', rootDark);
// Reference: #142d78 in OKLCH
console.log('\n#142d78 =', rgbToOklch([0x14, 0x2d, 0x78].map((x) => x / 255)).map((x) => +x.toFixed(4)).join(' '));
process.exit(f ? 1 : 0);
