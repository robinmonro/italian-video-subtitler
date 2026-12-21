import { afterEach, describe, expect, it, vi } from 'vitest';
import { COALESCE_MS, Editor, emptyDoc } from './editor.svelte';

describe('export settings', () => {
  afterEach(() => vi.useRealTimers());

  it('setExport/setStyle change the doc, mark it dirty and undo/redo', () => {
    const e = new Editor(emptyDoc());
    e.setExport({ captions: 'it', aspect: '9:16' });
    expect(e.doc.export).toMatchObject({ captions: 'it', aspect: '9:16', fill: 'blur' });
    expect(e.dirty).toBe(true);
    e.setStyle({ size: 1.2 });
    expect(e.doc.style).toEqual({ size: 1.2, position: 'bottom', y: null });
    expect(e.undo()).toBe('style');
    expect(e.doc.style.size).toBe(1);
    expect(e.undo()).toBe('export');
    expect(e.doc.export).toEqual(emptyDoc().export);
    e.redo();
    expect(e.doc.export.aspect).toBe('9:16');
  });

  it('no-op changes add no history; quick slider moves coalesce', () => {
    vi.useFakeTimers();
    const e = new Editor(emptyDoc());
    e.setExport({ captions: 'both' });
    expect(e.canUndo).toBe(false);
    e.setStyle({ size: 1.1 });
    e.setStyle({ size: 1.2 });
    e.setStyle({ size: 1.3 });
    expect(e.undoDepth).toBe(1);
    vi.advanceTimersByTime(COALESCE_MS + 1);
    e.setStyle({ size: 1.4 });
    expect(e.undoDepth).toBe(2);
    e.undo();
    expect(e.doc.style.size).toBe(1.3);
    e.undo();
    expect(e.doc.style.size).toBe(1);
  });
});
