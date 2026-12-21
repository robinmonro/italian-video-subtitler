import { describe, expect, it } from 'vitest';
import { GREEN, OUTLINE, RED, WHITE, burnWidth, fmtTime, layoutCaption, type CaptionInput, type Measure } from './overlay';

// Monospace stand-in: every char is 0.5 em wide; ink spans the advance, cap height 0.7 em.
const mono: Measure = (text, px) => ({ w: text.length * px * 0.5, l: 0, t: -px * 0.7, r: text.length * px * 0.5, b: 0 });

const cap = (over: Partial<CaptionInput> = {}): CaptionInput => ({
  it: 'ciao a tutti',
  en: 'hi everyone',
  speakerColor: '#142d78',
  style: { size: 1, position: 'bottom', y: null },
  captions: 'both',
  ...over,
});

describe('layoutCaption (port of subtitler_core.Renderer geometry)', () => {
  it('sizes text from the width and sits 2 line heights above the bottom', () => {
    const l = layoutCaption(1000, 2000, cap(), mono)!;
    const b = 66; // 1000 * 0.066
    const it = l.texts.filter((t) => t.px === 66);
    const en = l.texts.filter((t) => t.px === Math.trunc(b * 0.95));
    expect(it.map((t) => t.text)).toEqual(['ciao', 'a', 'tutti']);
    expect(en.map((t) => t.text)).toEqual(['hi everyone']);
    // total = row_h + gap + en_h; top = H - 2 * row_h - total
    const top = 2000 - 2 * b * 1.25 - (b * 1.25 + b * 0.55 + b * 1.2);
    expect(it[0].y).toBeCloseTo(top + b * 0.95);
    expect(en[0].y).toBeCloseTo(top + b * 1.25 + b * 0.55 + b * 0.95);
    // centred row: words separated by one space advance
    const sp = 33;
    const roww = (4 + 1 + 5) * 33 + 2 * sp;
    expect(it[0].x).toBeCloseTo((1000 - roww) / 2);
    expect(l.shadowOffset).toBeCloseTo(b * 0.05);
    expect(l.shadowBlur).toBeCloseTo(b * 0.12);
  });

  it('white text gets the speaker outline; no speaker → dark outline', () => {
    const a = layoutCaption(1080, 1920, cap(), mono)!;
    expect(a.texts.every((t) => t.color === WHITE && t.stroke === '#142d78' && t.strokeW === 4)).toBe(true);
    const n = layoutCaption(1080, 1920, cap({ speakerColor: null }), mono)!;
    expect(n.texts.every((t) => t.stroke === OUTLINE && t.strokeW === 2)).toBe(true);
  });

  it('honours export.captions', () => {
    expect(layoutCaption(360, 640, cap({ captions: 'it' }), mono)!.texts.map((t) => t.text)).toEqual(['ciao', 'a', 'tutti']);
    expect(layoutCaption(360, 640, cap({ captions: 'en' }), mono)!.texts.map((t) => t.text)).toEqual(['hi everyone']);
    expect(layoutCaption(360, 640, cap({ it: '', en: '' }), mono)).toBeNull();
  });

  it('draws corrections: green added part, X on wrong/extra, green fix above', () => {
    const l = layoutCaption(1000, 2000, cap({ it: '{+gl}i -il Roma>Milano', en: '' }), mono)!;
    const by = (s: string) => l.texts.find((t) => t.text === s)!;
    expect(by('gl').color).toBe(GREEN);
    expect(by('gl').stroke).toBe(OUTLINE); // green keeps the dark border
    expect(by('i').color).toBe(WHITE);
    expect(by('Milano').color).toBe(GREEN);
    expect(by('Milano').px).toBe(Math.trunc(66 * 0.85));
    expect(by('Milano').y).toBeCloseTo(by('Roma').y - 66 * 1.15);
    // two X marks → 2 white underlays + 2 red strokes each
    expect(l.lines.filter((x) => x.color === RED)).toHaveLength(4);
    expect(l.lines.filter((x) => x.color === WHITE)).toHaveLength(4);
    // the fix row adds fix height above the IT row
    const plain = layoutCaption(1000, 2000, cap({ it: 'a b Roma', en: '' }), mono)!;
    expect(by('Roma').y).toBeCloseTo(plain.texts[2].y);
    expect(by('Roma').y - l.texts[0].y).toBeCloseTo(0);
  });

  it('positions: top/middle table, custom y, size scale', () => {
    const top = layoutCaption(1000, 2000, cap({ style: { size: 1, position: 'top', y: null } }), mono)!;
    const custom = layoutCaption(1000, 2000, cap({ style: { size: 1, position: 'custom', y: 0.16 } }), mono)!;
    expect(top.texts[0].y).toBeCloseTo(custom.texts[0].y);
    expect(top.texts[0].y).toBeLessThan(1000);
    const big = layoutCaption(1000, 2000, cap({ style: { size: 1.5, position: 'bottom', y: null } }), mono)!;
    expect(big.texts[0].px).toBe(99);
  });

  it('wraps at 88% of the width and falls back to plain words on bad markup', () => {
    const l = layoutCaption(360, 640, cap({ it: 'parola '.repeat(12).trim(), en: '' }), mono)!;
    const rows = new Set(l.texts.map((t) => t.y));
    expect(rows.size).toBeGreaterThan(1);
    for (const t of l.texts) expect(t.x + t.text.length * t.px * 0.5).toBeLessThanOrEqual(360 * 0.94 + 0.01);
    const bad = layoutCaption(360, 640, cap({ it: 'ciao {+x', en: '' }), mono)!;
    expect(bad.texts.map((t) => t.text)).toEqual(['ciao', '{+x']);
  });
});

describe('burn-size layout', () => {
  it('lays out at the burn width and scales down (strokes/fonts not floored at small sizes)', () => {
    const big = layoutCaption(1080, 1920, cap(), mono)!;
    const small = layoutCaption(180, 320, cap(), mono, 1080)!;
    const k = 180 / 1080;
    expect(small.texts.length).toBe(big.texts.length);
    small.texts.forEach((t, i) => {
      expect(t.x).toBeCloseTo(big.texts[i].x * k);
      expect(t.y).toBeCloseTo(big.texts[i].y * k);
      expect(t.px).toBeCloseTo(big.texts[i].px * k);
      expect(t.strokeW).toBeCloseTo(4 * k); // not the Renderer's 2 px floor at 180 wide
    });
    expect(layoutCaption(180, 320, cap(), mono)!.texts[0].strokeW).toBe(2);
  });

  it('estimates the burn width like output_size (long edge 1920)', () => {
    expect(burnWidth(360, 640)).toBe(1080);
    expect(burnWidth(1280, 720)).toBe(1920);
    expect(burnWidth(0, 0)).toBe(0);
  });
});

describe('fmtTime', () => {
  it('formats to 0.1 s', () => {
    expect(fmtTime(0)).toBe('0:00.0');
    expect(fmtTime(12.34)).toBe('0:12.3');
    expect(fmtTime(59.96)).toBe('1:00.0');
    expect(fmtTime(125.5)).toBe('2:05.5');
    expect(fmtTime(NaN)).toBe('0:00.0');
  });
});
