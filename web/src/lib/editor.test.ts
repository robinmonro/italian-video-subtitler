import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { COALESCE_MS, Editor, MIN_DUR, emptyDoc, type Block, type CaptionDoc } from './editor.svelte';

function blk(id: string, start: number, end: number, it: string, en: string, extra: Partial<Block> = {}): Block {
  return { id, start, end, speaker: 'A', lang: 'it', it, en, ...extra };
}

function makeDoc(blocks: Block[]): CaptionDoc {
  const d = emptyDoc();
  d.version = 3;
  d.speakers.push({ id: 'B', name: 'Speaker 2', color: '#8c0a14' });
  d.blocks = blocks;
  return d;
}

function sample(): Editor {
  return new Editor(
    makeDoc([
      blk('b1', 0, 2, 'Ciao a tutti', 'Hi everyone'),
      blk('b2', 2.5, 5, 'Sono qui per voi', "I'm here for you"),
      blk('b3', 6, 8, 'Perfetto', 'Perfect'),
    ]),
    10,
  );
}

const ids = (e: Editor) => e.doc.blocks.map((b) => b.id);
const snap = (e: Editor) => JSON.stringify(e.toJSON());

/** Run op, then check undo restores the doc exactly and redo re-applies it. */
function roundTrip(e: Editor, op: () => unknown): void {
  const before = snap(e);
  op();
  const after = snap(e);
  expect(after).not.toBe(before);
  expect(e.undo()).not.toBeNull();
  expect(snap(e)).toBe(before);
  expect(e.redo()).not.toBeNull();
  expect(snap(e)).toBe(after);
}

describe('load / toJSON / dirty', () => {
  it('round-trips the doc and tracks dirty', () => {
    const e = sample();
    expect(e.dirty).toBe(false);
    expect(e.toJSON().blocks).toHaveLength(3);
    e.setText('b1', 'en', 'Hello all');
    expect(e.dirty).toBe(true);
    e.markSaved(4);
    expect(e.dirty).toBe(false);
    expect(e.toJSON().version).toBe(4);
  });

  it('toJSON is a plain copy, not live state', () => {
    const e = sample();
    const j = e.toJSON();
    j.blocks[0].it = 'changed';
    expect(e.doc.blocks[0].it).toBe('Ciao a tutti');
  });
});

describe('activeIndex', () => {
  it('binary-searches block times', () => {
    const e = sample();
    const at = (t: number) => {
      e.currentTime = t;
      return e.activeIndex;
    };
    expect(at(0)).toBe(0);
    expect(at(1.99)).toBe(0);
    expect(at(2)).toBe(-1);
    expect(at(2.5)).toBe(1);
    expect(at(5.5)).toBe(-1);
    expect(at(7)).toBe(2);
    expect(at(8)).toBe(-1);
    expect(at(-1)).toBe(-1);
  });

  it('follows edits', () => {
    const e = sample();
    e.currentTime = 5.5;
    expect(e.activeIndex).toBe(-1);
    e.setEnd('b2', 5.8);
    expect(e.activeIndex).toBe(1);
  });
});

describe('timing', () => {
  it('clamps start to the previous end and end to the next start', () => {
    const e = sample();
    expect(e.setStart('b2', 1)).toBe(2);
    expect(e.setEnd('b2', 9)).toBe(6);
    expect(e.setStart('b1', -3)).toBe(0);
    expect(e.setEnd('b3', 99)).toBe(10); // duration
  });

  it('keeps at least MIN_DUR', () => {
    const e = sample();
    expect(e.setStart('b3', 7.95)).toBeCloseTo(8 - MIN_DUR);
    expect(e.setEnd('b1', 0)).toBeCloseTo(MIN_DUR);
  });

  it('nudges by ±0.1 without float drift', () => {
    const e = sample();
    for (let k = 0; k < 3; k++) e.nudge('b2', 'start', 0.1);
    expect(e.block('b2').start).toBe(2.8);
    e.nudge('b2', 'end', -0.1);
    expect(e.block('b2').end).toBe(4.9);
    e.nudge('b1', 'end', 0.1);
    expect(e.block('b1').end).toBe(2.1);
  });

  it('a clamped no-op adds no undo entry', () => {
    const e = sample();
    e.setStart('b1', -1);
    expect(e.canUndo).toBe(false);
  });

  it('undo/redo setStart, setEnd, nudge', () => {
    const e = sample();
    roundTrip(e, () => e.setStart('b2', 2.2));
    roundTrip(e, () => e.setEnd('b2', 5.5));
    roundTrip(e, () => e.nudge('b3', 'start', -0.1));
  });
});

describe('split', () => {
  it('uses word timestamps for the split time', () => {
    const words: [number, number, string][] = [
      [0, 0.4, 'Ciao'],
      [0.5, 0.6, 'a'],
      [1.2, 2, 'tutti'],
    ];
    const e = new Editor(makeDoc([blk('b1', 0, 2, 'Ciao a tutti', 'Hi to everyone', { words })]));
    // after "a" (char 6) -> 2 of 3 words -> gap between "a" and "tutti"
    const id = e.split('b1', { char: 6 })!;
    const [a, b] = e.doc.blocks;
    expect(b.id).toBe(id);
    expect(a.end).toBe(0.9);
    expect(b.start).toBe(0.9);
    expect(a.it).toBe('Ciao a');
    expect(b.it).toBe('tutti');
    expect(a.words).toEqual(words.slice(0, 2));
    expect(b.words).toEqual(words.slice(2));
    expect(a.en + ' ' + b.en).toBe('Hi to everyone');
  });

  it('snaps a time split to the nearest word gap', () => {
    const words: [number, number, string][] = [
      [0, 0.4, 'uno'],
      [0.6, 1.0, 'due'],
      [1.4, 2.0, 'tre'],
    ];
    const e = new Editor(makeDoc([blk('b1', 0, 2, 'uno due tre', 'one two three', { words })]));
    e.split('b1', { time: 1.0 });
    const [a, b] = e.doc.blocks;
    expect(a.end).toBe(1.2);
    expect([a.it, b.it]).toEqual(['uno due', 'tre']);
    expect([a.en, b.en]).toEqual(['one two', 'three']);
    expect(b.words).toEqual([words[2]]);
  });

  it('falls back to a proportional split by characters', () => {
    const e = new Editor(makeDoc([blk('b1', 0, 4, 'aaaa bbbb cccc dddd', 'one two three four')]));
    e.split('b1', { char: 10 }); // after "bbbb" -> ratio 9/19
    const [a, b] = e.doc.blocks;
    expect(a.it).toBe('aaaa bbbb');
    expect(b.it).toBe('cccc dddd');
    expect(a.end).toBeCloseTo((4 * 9) / 19, 3);
    expect(b.start).toBe(a.end);
    expect(a.en).toBe('one two');
    expect(b.en).toBe('three four');
    expect(a.words).toBeUndefined();
  });

  it('splits at a time proportionally without words', () => {
    const e = new Editor(makeDoc([blk('b1', 0, 4, 'uno due tre otto', 'one two three four')]));
    e.split('b1', { time: 2 });
    const [a, b] = e.doc.blocks;
    expect(a.end).toBe(2);
    expect([a.it, b.it]).toEqual(['uno due', 'tre otto']);
    expect([a.en, b.en]).toEqual(['one two', 'three four']);
  });

  it('can split the EN field by char', () => {
    const e = new Editor(makeDoc([blk('b1', 0, 4, 'uno due tre quattro', 'one two three four')]));
    e.split('b1', { char: 7, field: 'en' });
    const [a, b] = e.doc.blocks;
    expect([a.en, b.en]).toEqual(['one two', 'three four']);
    expect(a.it).toBe('uno due');
  });

  it('keeps both halves ≥ MIN_DUR and refuses tiny blocks', () => {
    const e = new Editor(makeDoc([blk('b1', 0, 2, 'a b', 'a b'), blk('b2', 3, 3.5, 'x y', 'x y')]));
    e.split('b1', { time: 0.01 });
    expect(e.doc.blocks[0].end).toBe(MIN_DUR);
    expect(e.split('b2', { time: 3.2 })).toBeNull();
  });

  it('undo/redo', () => {
    const e = sample();
    roundTrip(e, () => e.split('b2', { char: 5 }));
    expect(ids(e)).toHaveLength(4);
    e.undo();
    expect(ids(e)).toEqual(['b1', 'b2', 'b3']);
  });
});

describe('merge / delete / insertAfter', () => {
  it('merges with the next block', () => {
    const e = sample();
    expect(e.merge('b1')).toBe(true);
    expect(e.doc.blocks[0]).toMatchObject({ id: 'b1', start: 0, end: 5, it: 'Ciao a tutti Sono qui per voi' });
    expect(e.doc.blocks[0].en).toBe("Hi everyone I'm here for you");
    expect(e.merge('b3')).toBe(false);
  });

  it('concatenates words', () => {
    const e = new Editor(
      makeDoc([
        blk('b1', 0, 1, 'a', 'a', { words: [[0, 1, 'a']] }),
        blk('b2', 1, 2, 'b', 'b', { words: [[1, 2, 'b']] }),
      ]),
    );
    e.merge('b1');
    expect(e.doc.blocks[0].words).toEqual([
      [0, 1, 'a'],
      [1, 2, 'b'],
    ]);
  });

  it('deletes', () => {
    const e = sample();
    e.delete('b2');
    expect(ids(e)).toEqual(['b1', 'b3']);
  });

  it('inserts into the gap after a block', () => {
    const e = sample();
    const id = e.insertAfter('b2')!;
    expect(ids(e)).toEqual(['b1', 'b2', id, 'b3']);
    expect(e.block(id)).toMatchObject({ start: 5, end: 6, it: '', en: '', speaker: 'A' });
    expect(e.insertAfter('b1')).not.toBeNull(); // 0.5 s gap
    expect(e.insertAfter('b2')).toBeNull(); // no gap left
    const last = e.insertAfter('b3')!;
    expect(e.block(last)).toMatchObject({ start: 8, end: 10 });
  });

  it('inserts at the start with null', () => {
    const e = new Editor(makeDoc([blk('b1', 1, 2, 'x', 'x')]));
    const id = e.insertAfter(null)!;
    expect(ids(e)[0]).toBe(id);
    expect(e.block(id)).toMatchObject({ start: 0, end: 1 });
  });

  it('undo/redo', () => {
    const e = sample();
    roundTrip(e, () => e.merge('b2'));
    roundTrip(e, () => e.delete('b1'));
    roundTrip(e, () => e.insertAfter('b2'));
  });
});

describe('speakers', () => {
  it('sets one block', () => {
    const e = sample();
    e.setSpeaker('b2', 'B');
    expect(e.doc.blocks.map((b) => b.speaker)).toEqual(['A', 'B', 'A']);
  });

  it('rejects unknown speakers', () => {
    const e = sample();
    expect(() => e.setSpeaker('b1', 'Z')).toThrow();
  });

  it('undo/redo setSpeaker incl. applyToFollowing', () => {
    const e = sample();
    const c = e.addSpeaker('Marco');
    roundTrip(e, () => e.setSpeaker('b1', 'B'));
    roundTrip(e, () => e.setSpeaker('b2', c, { applyToFollowing: true }));
    expect(e.doc.blocks.map((b) => b.speaker)).toEqual(['B', c, c]);
  });

  it('add / rename / recolour with validation', () => {
    const e = sample();
    const id = e.addSpeaker();
    expect(id).toBe('C');
    expect(e.doc.speakers[2]).toEqual({ id: 'C', name: 'Speaker 3', color: '#6a1b9a' });
    e.renameSpeaker('C', '  Yuki  ');
    expect(e.doc.speakers[2].name).toBe('Yuki');
    e.recolourSpeaker('C', '#00AA11');
    expect(e.doc.speakers[2].color).toBe('#00aa11');
    expect(() => e.recolourSpeaker('C', 'red')).toThrow();
    expect(() => e.recolourSpeaker('C', '#abc')).toThrow();
    expect(() => e.recolourSpeaker('C', '#12345g')).toThrow();
    expect(() => e.renameSpeaker('C', '   ')).toThrow();
    expect(() => e.addSpeaker('x', 'url(x)')).toThrow();
  });

  it('undo/redo speaker add, rename, recolour', () => {
    const e = sample();
    roundTrip(e, () => e.addSpeaker('Ana'));
    roundTrip(e, () => e.renameSpeaker('A', 'Robin'));
    roundTrip(e, () => e.recolourSpeaker('B', '#123456'));
  });
});

describe('applyToFollowing', () => {
  it('only changes later blocks that had the old speaker', () => {
    const e = new Editor(
      makeDoc([
        blk('b1', 0, 1, '', ''),
        blk('b2', 1, 2, '', ''),
        blk('b3', 2, 3, '', '', { speaker: 'B' }),
        blk('b4', 3, 4, '', ''),
      ]),
    );
    const c = e.addSpeaker();
    e.setSpeaker('b2', c, { applyToFollowing: true });
    expect(e.doc.blocks.map((b) => b.speaker)).toEqual(['A', c, 'B', c]);
    expect(e.undo()).toBe('speaker-following');
    expect(e.doc.blocks.map((b) => b.speaker)).toEqual(['A', 'A', 'B', 'A']);
  });
});

describe('text + typing coalescing', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-12-21T12:00:00Z'));
  });
  afterEach(() => vi.useRealTimers());

  it('undo/redo setText', () => {
    const e = sample();
    roundTrip(e, () => e.setText('b1', 'it', 'Ciao!'));
  });

  it('merges keystrokes within 1 s into one entry', () => {
    const e = sample();
    for (const s of ['C', 'Ci', 'Cia', 'Ciao']) {
      e.setText('b3', 'it', s);
      vi.advanceTimersByTime(200);
    }
    expect(e.undoDepth).toBe(1);
    expect(e.undo()).toBe('text');
    expect(e.block('b3').it).toBe('Perfetto');
    e.redo();
    expect(e.block('b3').it).toBe('Ciao');
  });

  it('starts a new entry after the window, on another field or block', () => {
    const e = sample();
    e.setText('b1', 'it', 'a');
    vi.advanceTimersByTime(COALESCE_MS + 1);
    e.setText('b1', 'it', 'ab');
    e.setText('b1', 'en', 'x');
    e.setText('b2', 'en', 'y');
    expect(e.undoDepth).toBe(4);
    e.undo();
    e.undo();
    e.undo();
    expect(e.block('b1').it).toBe('a');
  });

  it('does not coalesce across another command or an undo', () => {
    const e = sample();
    e.setText('b1', 'it', 'a');
    e.nudge('b1', 'end', 0.1);
    e.setText('b1', 'it', 'ab');
    expect(e.undoDepth).toBe(3);
    e.undo();
    e.setText('b1', 'it', 'abc');
    expect(e.undoDepth).toBe(3);
    expect(e.canRedo).toBe(false);
  });
});

describe('undo stack', () => {
  it('caps at 100 entries', () => {
    const e = sample();
    for (let k = 0; k < 120; k++) e.nudge('b2', 'start', k % 2 ? -0.1 : 0.1);
    expect(e.undoDepth).toBe(100);
  });

  it('a new command clears redo', () => {
    const e = sample();
    e.delete('b1');
    e.undo();
    expect(e.canRedo).toBe(true);
    e.delete('b2');
    expect(e.canRedo).toBe(false);
    expect(e.redo()).toBeNull();
  });
});

describe('nudge groups (long-press)', () => {
  it('merges nudges with the same group into one entry', () => {
    const e = sample();
    for (let k = 0; k < 5; k++) e.nudge('b2', 'end', 0.1, 'hold1');
    expect(e.block('b2').end).toBe(5.5);
    expect(e.undoDepth).toBe(1);
    e.nudge('b2', 'end', 0.1, 'hold2');
    expect(e.undoDepth).toBe(2);
    e.undo();
    e.undo();
    expect(e.block('b2').end).toBe(5);
    e.redo();
    expect(e.block('b2').end).toBe(5.5);
  });

  it('does not merge across another command', () => {
    const e = sample();
    e.nudge('b2', 'start', 0.1, 'g');
    e.setText('b2', 'it', 'x');
    e.nudge('b2', 'start', 0.1, 'g');
    expect(e.undoDepth).toBe(3);
  });
});

describe('duplicate', () => {
  it('copies into the gap after the block', () => {
    const e = sample();
    const id = e.duplicate('b2');
    expect(id).not.toBeNull();
    const c = e.block(id!);
    expect([c.start, c.end, c.it, c.en]).toEqual([5, 6, 'Sono qui per voi', "I'm here for you"]);
    expect(ids(e)[2]).toBe(id);
  });

  it('halves the block when there is no gap', () => {
    const e = new Editor(makeDoc([blk('b1', 0, 2, 'Ciao', 'Hi'), blk('b2', 2, 4, 'Sì', 'Yes')]), 10);
    const id = e.duplicate('b1')!;
    expect(e.block('b1').end).toBe(1);
    expect([e.block(id).start, e.block(id).end]).toEqual([1, 2]);
  });

  it('undo/redo', () => {
    const e = sample();
    roundTrip(e, () => e.duplicate('b3'));
  });
});

describe('applyRetranslation', () => {
  it('replaces the other-language line as one entry and adopts the next version', () => {
    const e = sample();
    const n = e.applyRetranslation(
      [
        { id: 'b1', it: 'stale server it', en: 'Hello all' },
        { id: 'b3', it: 'Perfetto', en: 'Perfect' },
        { id: 'zz', it: '', en: 'x' },
      ],
      4,
    );
    expect(n).toBe(1);
    expect(e.block('b1').it).toBe('Ciao a tutti'); // source line untouched
    expect(e.block('b1').en).toBe('Hello all');
    expect(e.doc.version).toBe(4);
    expect(e.undo()).toBe('retranslate');
    expect(e.block('b1').en).toBe('Hi everyone');
  });

  it('keeps the version when someone else saved in between', () => {
    const e = sample();
    e.applyRetranslation([{ id: 'b1', it: '', en: 'Hello' }], 6);
    expect(e.doc.version).toBe(3);
  });

  it('retranslates the IT line of an English block', () => {
    const e = new Editor(makeDoc([blk('b1', 0, 2, 'vecchio', 'Hello', { lang: 'en' })]), 10);
    e.applyRetranslation([{ id: 'b1', it: 'Ciao', en: 'server en' }]);
    expect([e.block('b1').it, e.block('b1').en]).toEqual(['Ciao', 'Hello']);
  });
});
