import { beforeEach, describe, expect, it, vi } from 'vitest';
import { emptyDoc, Editor, MAX_SPEAKERS, PALETTE, type Block } from './editor.svelte';
import { contrastWithWhite, initials, MIN_CONTRAST } from './speakers';

const blk = (id: string, start: number, speaker: string | null): Block => ({
  id,
  start,
  end: start + 1,
  speaker,
  lang: 'it',
  it: 'x',
  en: 'x',
});

function sample(): Editor {
  const d = emptyDoc();
  d.speakers.push({ id: 'B', name: 'Giulia', color: PALETTE[1] });
  d.blocks = [blk('b1', 0, 'A'), blk('b2', 1, 'B'), blk('b3', 2, 'A'), blk('b4', 3, 'B')];
  return new Editor(d);
}
const spk = (e: Editor) => e.doc.blocks.map((b) => b.speaker);

describe('speaker helpers', () => {
  it('initials', () => {
    expect(initials({ id: 'A', name: 'Speaker 2', color: '#000000' })).toBe('S2');
    expect(initials({ id: 'A', name: 'marco', color: '#000000' })).toBe('M');
    expect(initials({ id: 'C', name: '  ', color: '#000000' })).toBe('C');
    expect(initials(undefined)).toBe('–');
  });

  it('contrast with white', () => {
    expect(contrastWithWhite('#000000')).toBeCloseTo(21, 5);
    expect(contrastWithWhite('#ffffff')).toBeCloseTo(1, 5);
    for (const c of PALETTE) expect(contrastWithWhite(c)).toBeGreaterThanOrEqual(MIN_CONTRAST);
    expect(contrastWithWhite('#ffff00')).toBeLessThan(MIN_CONTRAST);
  });
});

describe('speaker store ops (F10)', () => {
  it('null speaker (plain note) and undo', () => {
    const e = sample();
    e.setSpeaker('b2', null, { applyToFollowing: true });
    expect(spk(e)).toEqual(['A', null, 'A', null]);
    e.undo();
    expect(spk(e)).toEqual(['A', 'B', 'A', 'B']);
  });

  it('add + assign is one undo entry; caps at MAX_SPEAKERS', () => {
    const e = sample();
    const c = e.addSpeaker(undefined, undefined, { block: 'b1', applyToFollowing: true });
    expect(e.doc.speakers.at(-1)).toEqual({ id: c, name: 'Speaker 3', color: PALETTE[2] });
    expect(spk(e)).toEqual([c, 'B', c, 'B']);
    expect(e.undo()).toBe('speaker-add');
    expect(spk(e)).toEqual(['A', 'B', 'A', 'B']);
    expect(e.doc.speakers).toHaveLength(2);
    while (e.doc.speakers.length < MAX_SPEAKERS) e.addSpeaker();
    expect(new Set(e.doc.speakers.map((s) => s.color)).size).toBe(MAX_SPEAKERS);
    expect(() => e.addSpeaker()).toThrow();
  });

  it('next colour skips colours already used', () => {
    const e = sample();
    e.recolourSpeaker('A', PALETTE[2]);
    e.addSpeaker();
    expect(e.doc.speakers.at(-1)!.color).toBe(PALETTE[0]);
  });

  it('names are capped at 30 chars', () => {
    const e = sample();
    e.renameSpeaker('A', 'x'.repeat(40));
    expect(e.doc.speakers[0].name).toHaveLength(30);
  });

  it('delete: unused directly, used only with a reassign; undo restores', () => {
    const e = sample();
    const c = e.addSpeaker();
    e.deleteSpeaker(c);
    expect(e.doc.speakers.map((s) => s.id)).toEqual(['A', 'B']);
    expect(() => e.deleteSpeaker('B')).toThrow();
    expect(() => e.deleteSpeaker('B', 'B')).toThrow();
    expect(() => e.deleteSpeaker('B', 'Z')).toThrow();
    expect(e.speakerUses('B')).toBe(2);
    e.deleteSpeaker('B', 'A');
    expect(spk(e)).toEqual(['A', 'A', 'A', 'A']);
    expect(e.doc.speakers.map((s) => s.id)).toEqual(['A']);
    e.undo();
    expect(spk(e)).toEqual(['A', 'B', 'A', 'B']);
    expect(e.doc.speakers.map((s) => s.id)).toEqual(['A', 'B']);
    e.redo();
    e.deleteSpeaker('A', null);
    expect(spk(e)).toEqual([null, null, null, null]);
    expect(e.doc.speakers).toEqual([]);
  });
});

describe('speaker edit coalescing', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-12-21T12:00:00Z'));
  });

  it('colour drags and name typing coalesce; plain calls do not', () => {
    const e = sample();
    e.recolourSpeaker('A', '#111111', { coalesce: true });
    e.recolourSpeaker('A', '#222222', { coalesce: true });
    e.recolourSpeaker('A', '#333333', { coalesce: true });
    expect(e.undoDepth).toBe(1);
    e.renameSpeaker('A', 'R', { coalesce: true });
    e.renameSpeaker('A', 'Ro', { coalesce: true });
    expect(e.undoDepth).toBe(2);
    e.undo();
    expect(e.doc.speakers[0].name).toBe('Speaker 1');
    e.undo();
    expect(e.doc.speakers[0].color).toBe(PALETTE[0]);
    e.recolourSpeaker('A', '#111111');
    e.recolourSpeaker('A', '#222222');
    expect(e.undoDepth).toBe(2);
    vi.useRealTimers();
  });
});
