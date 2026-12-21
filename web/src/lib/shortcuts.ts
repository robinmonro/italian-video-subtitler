// Desktop keyboard shortcuts for the editor (build step F14; docs/WEBSITE_PLAN.md §4).
// `shortcutFor` maps a keydown to an action; Editor.svelte runs the playback/history/help
// ones and BlockEditor.svelte the ones on the open block (it only exists while one is open).
//
// Rules:
// - Plain keys (Space/K, J/L, Alt+[ / Alt+], ?) are ignored while typing in a text field.
//   Space is also left alone on buttons, links and summaries, where it activates them.
// - Ctrl/⌘ chords work everywhere, except undo/redo inside a text field: there the field's
//   native undo wins (its typing is already in the store, one entry per second, so native
//   undo still goes through the store via `input` events). The Undo/Redo buttons remain.
// - Inside a dialog (sheets, the speaker picker) only undo/redo work, as before F14.

export type Action =
  | 'toggle'
  | 'back'
  | 'forward'
  | 'setStart'
  | 'setEnd'
  | 'split'
  | 'merge'
  | 'undo'
  | 'redo'
  | 'help';

/** Seconds J/L move the playhead. */
export const SEEK_STEP = 1;

type KeyLike = Pick<
  KeyboardEvent,
  'key' | 'code' | 'ctrlKey' | 'metaKey' | 'altKey' | 'shiftKey' | 'defaultPrevented' | 'isComposing' | 'target'
>;

const NON_TEXT_INPUTS = new Set(['range', 'checkbox', 'radio', 'button', 'submit', 'reset', 'color', 'file', 'image']);

/** A field where keys type text (so plain-key shortcuts and Ctrl+Z belong to it). */
export function isTextField(t: EventTarget | null): boolean {
  if (typeof Element === 'undefined' || !(t instanceof Element)) return false;
  if (t instanceof HTMLTextAreaElement || t instanceof HTMLSelectElement) return true;
  if (t instanceof HTMLInputElement) return !NON_TEXT_INPUTS.has(t.type);
  return t instanceof HTMLElement && t.isContentEditable;
}

function activatesOnSpace(t: EventTarget | null): boolean {
  return (
    typeof Element !== 'undefined' &&
    t instanceof Element &&
    !!t.closest('button, a[href], summary, input, select, textarea, [role=button], [role=checkbox], [role=switch]')
  );
}

export function shortcutFor(e: KeyLike): Action | null {
  if (e.defaultPrevented || e.isComposing) return null;
  const t = e.target;
  const inDialog = typeof Element !== 'undefined' && t instanceof Element && !!t.closest('dialog');
  const typing = isTextField(t);
  const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;

  if (e.ctrlKey || e.metaKey) {
    if (e.altKey) return null;
    if (!inDialog && e.shiftKey && (e.code === 'KeyS' || k === 's')) return 'split';
    if (!inDialog && e.shiftKey && (e.code === 'KeyM' || k === 'm')) return 'merge';
    const z = e.code === 'KeyZ' || k === 'z';
    if (z && !e.shiftKey) return typing ? null : 'undo';
    if ((z && e.shiftKey) || (k === 'y' && !e.shiftKey)) return typing ? null : 'redo';
    return null;
  }
  if (typing || inDialog) return null;
  if (e.altKey) {
    // e.code: Alt/Option changes e.key on macOS (Option+[ types “).
    if (e.code === 'BracketLeft') return 'setStart';
    if (e.code === 'BracketRight') return 'setEnd';
    return null;
  }
  if (k === '?') return 'help';
  if (e.shiftKey) return null;
  if (k === ' ') return activatesOnSpace(t) ? null : 'toggle';
  if (k === 'k') return 'toggle';
  if (k === 'j') return 'back';
  if (k === 'l') return 'forward';
  return null;
}

/** Rows for the "?" dialog, with ⌘/⌥ on Apple platforms. */
export function shortcutList(apple = isApple()): { keys: string[]; label: string }[] {
  const mod = apple ? '⌘' : 'Ctrl';
  const alt = apple ? '⌥' : 'Alt';
  return [
    { keys: ['Space', 'K'], label: 'Play or pause' },
    { keys: ['J'], label: `Back ${SEEK_STEP} s` },
    { keys: ['L'], label: `Forward ${SEEK_STEP} s` },
    { keys: [`${alt} [`], label: 'Set start of the open caption to the playhead' },
    { keys: [`${alt} ]`], label: 'Set end of the open caption to the playhead' },
    { keys: [`${mod} Shift S`], label: 'Split the open caption (at the cursor when typing)' },
    { keys: [`${mod} Shift M`], label: 'Merge the open caption with the next' },
    { keys: [`${mod} Z`], label: 'Undo (in a text box: undo typing)' },
    { keys: [`${mod} Shift Z`], label: 'Redo' },
    { keys: ['?'], label: 'Show these shortcuts' },
  ];
}

function isApple(): boolean {
  return typeof navigator !== 'undefined' && /Mac|iPhone|iPad|iPod/.test(navigator.platform || navigator.userAgent);
}
