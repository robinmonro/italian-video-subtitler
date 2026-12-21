// Key → action mapping (DOM-dependent rules, i.e. text fields and dialogs, are in e2e/shortcuts.spec.ts).
import { describe, expect, it } from 'vitest';
import { shortcutFor, shortcutList } from './shortcuts';

function key(k: string, mods: Partial<KeyboardEvent> = {}) {
  const code = /^[a-z]$/i.test(k) ? `Key${k.toUpperCase()}` : k === ' ' ? 'Space' : '';
  return shortcutFor({
    key: k,
    code,
    ctrlKey: false,
    metaKey: false,
    altKey: false,
    shiftKey: false,
    defaultPrevented: false,
    isComposing: false,
    target: null,
    ...mods,
  });
}

describe('shortcutFor', () => {
  it('maps playback keys', () => {
    expect(key(' ')).toBe('toggle');
    expect(key('k')).toBe('toggle');
    expect(key('K', { shiftKey: true })).toBeNull();
    expect(key('j')).toBe('back');
    expect(key('l')).toBe('forward');
    expect(key('?', { shiftKey: true })).toBe('help');
    expect(key('x')).toBeNull();
  });

  it('uses the physical bracket keys with Alt (Option changes e.key on macOS)', () => {
    expect(key('“', { altKey: true, code: 'BracketLeft' } as Partial<KeyboardEvent>)).toBe('setStart');
    expect(key('‘', { altKey: true, code: 'BracketRight' } as Partial<KeyboardEvent>)).toBe('setEnd');
    expect(key('[', { code: 'BracketLeft' } as Partial<KeyboardEvent>)).toBeNull();
  });

  it('maps Ctrl and ⌘ chords', () => {
    for (const m of [{ ctrlKey: true }, { metaKey: true }]) {
      expect(key('S', { ...m, shiftKey: true })).toBe('split');
      expect(key('M', { ...m, shiftKey: true })).toBe('merge');
      expect(key('z', m)).toBe('undo');
      expect(key('Z', { ...m, shiftKey: true })).toBe('redo');
      expect(key('y', m)).toBe('redo');
      expect(key('s', m)).toBeNull(); // the browser's Save stays alone
      expect(key('z', { ...m, altKey: true })).toBeNull();
    }
  });

  it('ignores handled and composing events', () => {
    expect(key('k', { defaultPrevented: true })).toBeNull();
    expect(key('k', { isComposing: true })).toBeNull();
  });
});

describe('shortcutList', () => {
  it('names the platform modifiers', () => {
    expect(shortcutList(true).map((r) => r.keys.join())).toContain('⌘ Shift S');
    expect(shortcutList(false).map((r) => r.keys.join())).toContain('Ctrl Z');
    expect(shortcutList(false).map((r) => r.keys.join())).toContain('Alt [');
  });
});
