// Speaker helpers shared by the chip, the picker and the Speakers sheet (build step F10).
import type { Speaker } from './editor.svelte';

/** Plain-language names for PALETTE (same order), for screen readers. */
export const PALETTE_NAMES = ['dark blue', 'deep red', 'purple', 'orange', 'teal', 'magenta'];

/** Captions draw white text over the speaker outline; below this contrast we warn. */
export const MIN_CONTRAST = 3;

/** Chip text: the first letters of the first two words ("Speaker 2" → "S2"), or "–" for none. */
export function initials(sp: Speaker | undefined | null): string {
  if (!sp) return '–';
  const words = sp.name.trim().split(/\s+/u).filter(Boolean);
  const s = words
    .slice(0, 2)
    .map((w) => Array.from(w)[0])
    .join('');
  return (s || sp.id).toLocaleUpperCase();
}

function luminance(hex: string): number {
  const ch = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
}

/** WCAG contrast ratio of white against `hex` (#rrggbb). */
export function contrastWithWhite(hex: string): number {
  return 1.05 / (luminance(hex) + 0.05);
}
