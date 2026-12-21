// Caption overlay layout: a TypeScript port of subtitler_core.Renderer.render() geometry,
// so the editor's DOM overlay lines up with the burned-in caption. Pure (no DOM): the
// caller supplies text measurement. Units are CSS px of the rendered video (W x H).
import type { CaptionStyle, ExportSettings } from './editor.svelte';
import { MarkupError, parseIt, renderTokens, type Segment, type Token } from './markup';

/** Ink box and advance of `text` at `px`, relative to the pen origin on the baseline
 *  (PIL getbbox(anchor="ls"): top is negative). */
export interface Metrics {
  w: number;
  l: number;
  t: number;
  r: number;
  b: number;
}
export type Measure = (text: string, px: number) => Metrics;

/** Same table as app/render.py POSITIONS (null: sit `BOTTOM` line heights above the edge). */
export const POSITIONS: Record<string, number | null> = { bottom: null, middle: 0.5, top: 0.16 };
export const BOTTOM = 2.0;

export const WHITE = '#ffffff';
export const GREEN = 'rgb(120, 225, 95)';
export const RED = 'rgb(235, 35, 35)';
/** Plain dark outline (green text, or a speaker without a colour). */
export const OUTLINE = 'rgba(0, 0, 0, 0.588)';
export const SHADOW = 'rgba(0, 0, 0, 0.784)';

export interface OverlayText {
  /** Pen origin x and baseline y. */
  x: number;
  y: number;
  text: string;
  px: number;
  color: string;
  /** Outline colour and width (outward, like PIL stroke_width). */
  stroke: string;
  strokeW: number;
}

export interface OverlayLine {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
  width: number;
  color: string;
}

export interface OverlayLayout {
  texts: OverlayText[];
  /** Correction X strokes, in draw order (white underlay, then red). */
  lines: OverlayLine[];
  shadowOffset: number;
  /** Gaussian sigma of the soft shadow (PIL GaussianBlur radius). */
  shadowBlur: number;
}

export interface CaptionInput {
  it: string;
  en: string;
  /** Speaker outline colour; null → plain dark outline. */
  speakerColor: string | null;
  style: CaptionStyle;
  captions: ExportSettings['captions'];
}

/** Parse IT markup, falling back to plain words while the user is mid-edit. */
export function itTokens(text: string): Token[] {
  try {
    return parseIt(text);
  } catch (e) {
    if (!(e instanceof MarkupError)) throw e;
    return text.split(/\s+/u).filter(Boolean).map((t) => ({ t }));
  }
}

interface Laid {
  part: Segment;
  x: number;
  w: number;
}
interface LaidToken {
  w: number;
  parts: Laid[];
}

/**
 * Lay out `cap` for a W x H picture (CSS px). `burnW` is the width the burn is rendered at:
 * the geometry (including the Renderer's integer font sizes and minimum stroke widths) is
 * computed at that size and scaled by W / burnW, so the overlay looks like the burn shrunk
 * to the screen rather than a fresh small render. Default: W (render at the shown size).
 */
export function layoutCaption(
  W: number,
  H: number,
  cap: CaptionInput,
  measure: Measure,
  burnW: number = W,
): OverlayLayout | null {
  if (!(W > 0 && H > 0 && burnW > 0)) return null;
  const k = W / burnW;
  const m = (text: string, px: number): Metrics => {
    const r = measure(text, px * k);
    return { w: r.w / k, l: r.l / k, t: r.t / k, r: r.r / k, b: r.b / k };
  };
  const l = layoutAt(burnW, H / k, cap, m);
  if (!l || k === 1) return l;
  return {
    texts: l.texts.map((t) => ({ ...t, x: t.x * k, y: t.y * k, px: t.px * k, strokeW: t.strokeW * k })),
    lines: l.lines.map((x) => ({ ...x, x0: x.x0 * k, y0: x.y0 * k, x1: x.x1 * k, y1: x.y1 * k, width: x.width * k })),
    shadowOffset: l.shadowOffset * k,
    shadowBlur: l.shadowBlur * k,
  };
}

/** Burn width for a picture of intrinsic size vw x vh when exported at the source aspect
 *  (app/render.py output_size: long edge capped at 1920; assumes the source is at least that). */
export function burnWidth(vw: number, vh: number): number {
  const long = Math.max(vw, vh);
  if (!(long > 0)) return 0;
  return Math.max(2, Math.round((vw * 1920) / long / 2) * 2);
}

function layoutAt(W: number, H: number, cap: CaptionInput, measure: Measure): OverlayLayout | null {
  const showIt = cap.captions === 'both' || cap.captions === 'it';
  const showEn = cap.captions === 'both' || cap.captions === 'en';
  const scale = (cap.style.size || 1) * (Math.min(W, H) / W);
  const yPos = cap.style.y ?? POSITIONS[cap.style.position] ?? null;

  const b = W * 0.066 * scale;
  const itPx = Math.trunc(b);
  const enPx = Math.trunc(b * 0.95);
  const fxPx = Math.trunc(b * 0.85);
  const maxw = W * 0.88;
  const len = (s: string, px: number) => measure(s, px).w;

  const layoutToken = (parts: Segment[]): LaidToken => {
    const whole = parts.length === 1;
    const out: Laid[] = [];
    let x = 0;
    for (const p of parts) {
      let pw = len(p.text, itPx);
      if (p.kind === 'wrong' || p.kind === 'extra') pw = Math.max(pw, b * (whole ? 0.9 : 0.62));
      out.push({ part: p, x, w: pw });
      x += pw;
    }
    return { w: x, parts: out };
  };

  const sp = len(' ', itPx);
  const itRows: LaidToken[][] = [];
  if (showIt) {
    let cur: LaidToken[] = [];
    let curw = 0;
    for (const tok of renderTokens(itTokens(cap.it))) {
      const lt = layoutToken(tok);
      let add = lt.w + (cur.length ? sp : 0);
      if (cur.length && curw + add > maxw) {
        itRows.push(cur);
        cur = [];
        curw = 0;
        add = lt.w;
      }
      cur.push(lt);
      curw += add;
    }
    if (cur.length) itRows.push(cur);
  }

  const enRows: string[] = [];
  if (showEn) {
    let cur = '';
    for (const w of cap.en.split(/\s+/u).filter(Boolean)) {
      const cand = (cur + ' ' + w).trim();
      if (cur && len(cand, enPx) > maxw) {
        enRows.push(cur);
        cur = w;
      } else cur = cand;
    }
    if (cur) enRows.push(cur);
  }
  if (!itRows.length && !enRows.length) return null;

  const rowH = b * 1.25;
  const fixH = b * 1.05;
  const enH = b * 1.2;
  const gap = itRows.length ? b * 0.55 : 0;
  const hasFix = (r: LaidToken[]) => r.some((t) => t.parts.some((p) => p.part.fix));
  const heights = itRows.map((r) => (hasFix(r) ? fixH : 0) + rowH);
  const total = heights.reduce((a, h) => a + h, 0) + (enRows.length ? gap + enH * enRows.length : 0);
  const top = yPos === null ? H - BOTTOM * rowH - total : H * yPos - total / 2;

  const spk = cap.speakerColor;
  const spkW = Math.max(2, Math.round(b * 0.06));
  const darkW = Math.max(1, Math.trunc(b * 0.03));
  const text = (x: number, y: number, s: string, px: number, color: string): OverlayText =>
    color === WHITE && spk
      ? { x, y, text: s, px, color, stroke: spk, strokeW: spkW }
      : { x, y, text: s, px, color, stroke: OUTLINE, strokeW: darkW };

  const texts: OverlayText[] = [];
  const xs: [number, number, number, number, boolean][] = [];
  let yy = top;
  itRows.forEach((r, i) => {
    const rh = heights[i];
    const baseY = yy + (rh - rowH) + b * 0.95;
    const roww = r.reduce((a, t) => a + t.w, 0) + sp * (r.length - 1);
    let x = (W - roww) / 2;
    for (const tok of r) {
      const whole = tok.parts.length === 1;
      for (const { part: p, x: px, w: pw } of tok.parts) {
        const kind = p.kind;
        const sx = x + px;
        const m = measure(p.text, itPx);
        const tx = sx + (pw - m.w) / 2;
        texts.push(text(tx, baseY, p.text, itPx, kind === 'added' ? GREEN : WHITE));
        if (kind === 'wrong' || kind === 'extra') {
          const cx = tx + (m.l + m.r) / 2;
          const cy = baseY + (m.t + m.b) / 2;
          let hx: number;
          let hy: number;
          if (whole) {
            hx = Math.max((m.r - m.l) / 2 + b * 0.05, (m.b - m.t) * 0.5);
            hy = (m.b - m.t) * 0.6;
          } else {
            hx = Math.max((m.r - m.l) / 2, pw / 2 - b * 0.02);
            hy = Math.min((m.b - m.t) * 0.6, hx * 1.1);
          }
          xs.push([cx, cy, hx, hy, whole]);
          if (kind === 'wrong' && p.fix) {
            const fx = sx + (pw - len(p.fix, fxPx)) / 2;
            texts.push(text(fx, baseY - b * 1.15, p.fix, fxPx, GREEN));
          }
        }
      }
      x += tok.w + sp;
    }
    yy += rh;
  });
  if (enRows.length) {
    yy += gap;
    for (const row of enRows) {
      texts.push(text((W - len(row, enPx)) / 2, yy + b * 0.95, row, enPx, WHITE));
      yy += enH;
    }
  }

  const lines: OverlayLine[] = [];
  for (const [cx, cy, hx, hy, whole] of xs) {
    const k = whole ? 1.0 : 0.75;
    const lw = Math.max(3, Math.trunc(b * 0.12 * k));
    const strokes: [number, number, number, number][] = [
      [cx - hx, cy - hy, cx + hx, cy + hy],
      [cx - hx, cy + hy, cx + hx, cy - hy],
    ];
    const under = lw + Math.max(3, Math.trunc(b * 0.07 * k));
    for (const [x0, y0, x1, y1] of strokes) lines.push({ x0, y0, x1, y1, width: under, color: WHITE });
    for (const [x0, y0, x1, y1] of strokes) lines.push({ x0, y0, x1, y1, width: lw, color: RED });
  }

  return { texts, lines, shadowOffset: b * 0.05, shadowBlur: b * 0.12 };
}

/** "m:ss.d" (times are shown to 0.1 s). */
export function fmtTime(t: number): string {
  if (!Number.isFinite(t) || t < 0) t = 0;
  const d = Math.round(t * 10);
  const m = Math.floor(d / 600);
  const s = (d % 600) / 10;
  return `${m}:${s < 10 ? '0' : ''}${s.toFixed(1)}`;
}
