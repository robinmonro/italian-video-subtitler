<script lang="ts">
  // Inline editor for one caption block (build steps F8, F9; docs/WEBSITE_PLAN.md §4).
  // IT/EN auto-growing textareas (IT shows markup errors but never blocks typing), start/end
  // Set-to-playhead and ±0.1 s (long-press repeats), Split / Merge / More.
  import { api, ApiError } from '../lib/api';
  import type { Block, Editor, Field, SplitAt } from '../lib/editor.svelte';
  import { hold } from '../lib/hold';
  import { validateIt } from '../lib/markup';
  import { fmtTime } from '../lib/overlay';
  import { shortcutFor } from '../lib/shortcuts';
  import { initials } from '../lib/speakers';
  import Icon from './Icon.svelte';
  import SpeakerPicker from './SpeakerPicker.svelte';
  import Waveform from './Waveform.svelte';

  let {
    editor,
    block,
    projectId,
    onclose,
    onselect,
    notify,
    onspeaker,
    beforeRetranslate,
    seek,
  }: {
    editor: Editor;
    block: Block;
    projectId: string;
    /** Close the editor; `refocus` moves focus back to the block's row. */
    onclose: (refocus: boolean) => void;
    /** Open another block (after insert/duplicate). */
    onselect: (id: string) => void;
    /** Undo toast: `undo` false for a plain notice. */
    notify: (msg: string, undo?: boolean) => void;
    onspeaker?: (id: string) => void;
    /** e.g. flush autosave, so the server translates the text as edited. */
    beforeRetranslate?: () => Promise<unknown>;
    /** Move the playhead (tapping the fine-timing waveform). */
    seek?: (t: number) => void;
  } = $props();

  /** Playhead counts as "inside" the block only this far from its edges. */
  const EDGE = 0.05;

  const id = $derived(block.id);
  const index = $derived(editor.doc.blocks.findIndex((b) => b.id === block.id));
  const isLast = $derived(index === editor.doc.blocks.length - 1);
  const speaker = $derived(editor.doc.speakers.find((s) => s.id === block.speaker));
  const itError = $derived(validateIt(block.it, 'Correction marks'));
  const t = $derived(editor.currentTime);
  const playheadInside = $derived(t > block.start + EDGE && t < block.end - EDGE);

  let itArea: HTMLTextAreaElement | undefined = $state();
  let enArea: HTMLTextAreaElement | undefined = $state();
  let splitBtn: HTMLButtonElement | undefined = $state();
  let more: HTMLDetailsElement | undefined = $state();
  let chipBtn: HTMLButtonElement | undefined = $state();
  let pickerOpen = $state(false);
  let busy = $state(false);
  let error = $state('');

  /** Caret of the text field last focused, kept until focus moves anywhere but Split. */
  let caret: { field: Field; pos: number } | null = null;

  function noteCaret(field: Field, el: HTMLTextAreaElement) {
    caret = { field, pos: el.selectionStart };
  }
  function onDocFocus(e: FocusEvent) {
    if (e.target !== splitBtn && e.target !== itArea && e.target !== enArea) caret = null;
  }
  function beforeSplit() {
    // Pointer: the textarea still has focus here (it moves on mousedown).
    const a = document.activeElement;
    if (a === itArea && itArea) noteCaret('it', itArea);
    else if (a === enArea && enArea) noteCaret('en', enArea);
  }

  /** Fit a textarea's height to its content (CSSOM height: allowed by the CSP). */
  function fit(node: HTMLTextAreaElement | undefined) {
    if (!node?.offsetWidth) return;
    node.style.height = 'auto';
    node.style.height = `${node.scrollHeight + 2}px`;
  }
  /** Attachment: re-fit on typing and on width changes. */
  function grow(node: HTMLTextAreaElement) {
    const f = () => fit(node);
    node.addEventListener('input', f);
    const ro = new ResizeObserver(f);
    ro.observe(node);
    return () => {
      node.removeEventListener('input', f);
      ro.disconnect();
    };
  }
  // Re-fit when the text changes from outside (undo, retranslate).
  $effect(() => {
    void block.it;
    void block.en;
    fit(itArea);
    fit(enArea);
  });

  const edit = (field: Field) => (e: Event & { currentTarget: HTMLTextAreaElement }) =>
    editor.setText(id, field, e.currentTarget.value);

  /** Shortcuts on the open block (lib/shortcuts.ts); Ctrl/⌘+Shift+S splits at the caret. */
  function onShortcut(e: KeyboardEvent) {
    const a = shortcutFor(e);
    if (a === 'split') {
      beforeSplit();
      split();
    } else if (a === 'merge') {
      if (!isLast) merge();
    } else if (a === 'setStart') setStart();
    else if (a === 'setEnd') setEnd();
    else return;
    e.preventDefault();
  }

  // ------------------------------------------------------------ timing

  const setStart = () => editor.setStart(id, editor.currentTime);
  const setEnd = () => editor.setEnd(id, editor.currentTime);
  const nudge = (edge: 'start' | 'end', d: number) => (group: string) => editor.nudge(id, edge, d, group);

  // ------------------------------------------------------------ structure

  function split(at?: SplitAt) {
    const b = block;
    const c = caret;
    caret = null;
    if (!at) {
      const len = c ? b[c.field].trimEnd().length : 0;
      if (c && c.pos > 0 && c.pos < len) at = { char: c.pos, field: c.field };
      else if (playheadInside) at = { time: t };
      else at = { time: (b.start + b.end) / 2 };
    }
    if (editor.split(b.id, at)) notify('Caption split');
    else notify('Too short to split', false);
  }

  function merge() {
    if (editor.merge(id)) notify('Captions merged');
  }

  function closeMore() {
    if (more) more.open = false;
  }

  function remove() {
    closeMore();
    const was = id;
    onclose(false);
    editor.delete(was);
    notify('Caption deleted');
  }

  function insertAfter() {
    closeMore();
    const nid = editor.insertAfter(id);
    if (!nid) return notify('No room after this caption', false);
    onselect(nid);
    notify('Caption added');
  }

  function duplicate() {
    closeMore();
    const nid = editor.duplicate(id);
    if (!nid) return notify('Too short to duplicate', false);
    onselect(nid);
    notify('Caption duplicated');
  }

  async function retranslate() {
    closeMore();
    busy = true;
    error = '';
    try {
      await beforeRetranslate?.();
      const r = await api.post<{ version: number; blocks: Block[]; missing: string[] }>(
        `/projects/${encodeURIComponent(projectId)}/retranslate`,
        { block_ids: [id] },
      );
      const n = editor.applyRetranslation(r.blocks, r.version);
      notify(n ? 'Line retranslated' : 'Translation unchanged', n > 0);
    } catch (e) {
      error = e instanceof ApiError && e.status !== 0 ? `Could not retranslate (${e.message}).` : 'Could not retranslate — check your connection.';
    } finally {
      busy = false;
    }
  }

  function onkeydown(e: KeyboardEvent) {
    if (e.key !== 'Escape') return;
    e.preventDefault();
    if (more?.open) {
      more.open = false;
      more.querySelector('summary')?.focus();
    } else onclose(true);
  }
</script>

<svelte:document onfocusin={onDocFocus} />
<svelte:window onkeydown={onShortcut} />

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<div class="be" role="group" aria-label="Edit caption at {fmtTime(block.start)}" {onkeydown} data-testid="block-editor">
  <div class="head">
    <button
      class="speaker-chip"
      type="button"
      bind:this={chipBtn}
      style:background={speaker?.color ?? 'var(--text-muted)'}
      aria-label="Speaker: {speaker ? speaker.name || speaker.id : 'none'}. Change speaker"
      aria-haspopup="dialog"
      data-testid="speaker-chip"
      onclick={() => {
        pickerOpen = true;
        onspeaker?.(id);
      }}>{initials(speaker)}</button
    >
    {#if pickerOpen}
      <SpeakerPicker
        {editor}
        {block}
        {notify}
        onclose={() => {
          pickerOpen = false;
          chipBtn?.focus();
        }}
      />
    {/if}
    <span class="range" data-testid="block-range">{fmtTime(block.start)} → {fmtTime(block.end)}</span>
    <button class="btn close" type="button" aria-label="Close editor" onclick={() => onclose(true)}><Icon name="close" /></button>
  </div>

  <label class="field">
    <span>Italian</span>
    <textarea
      bind:this={itArea}
      rows="1"
      value={block.it}
      lang="it"
      spellcheck="true"
      aria-invalid={itError ? 'true' : undefined}
      aria-describedby={itError ? `it-err-${id}` : undefined}
      oninput={edit('it')}
      onblur={(e) => noteCaret('it', e.currentTarget)}
      {@attach grow}
    ></textarea>
    {#if itError}
      <span class="err" id="it-err-{id}" data-testid="it-error">{itError}</span>
    {/if}
  </label>
  <label class="field">
    <span>English</span>
    <textarea
      bind:this={enArea}
      rows="1"
      value={block.en}
      lang="en"
      oninput={edit('en')}
      onblur={(e) => noteCaret('en', e.currentTarget)}
      {@attach grow}
    ></textarea>
  </label>

  <div class="timing">
    <span class="lbl">Start</span>
    <span class="time" data-testid="start-time">{fmtTime(block.start)}</span>
    <button class="btn" type="button" aria-label="Set start to playhead" onclick={setStart}><Icon name="set-start" size={18} />Set</button>
    <button class="btn nudge" type="button" aria-label="Start 0.1 s earlier" {@attach hold(nudge('start', -0.1))}><Icon name="minus" size={18} /></button>
    <button class="btn nudge" type="button" aria-label="Start 0.1 s later" {@attach hold(nudge('start', 0.1))}><Icon name="plus" size={18} /></button>

    <span class="lbl">End</span>
    <span class="time" data-testid="end-time">{fmtTime(block.end)}</span>
    <button class="btn" type="button" aria-label="Set end to playhead" onclick={setEnd}>Set<Icon name="set-end" size={18} /></button>
    <button class="btn nudge" type="button" aria-label="End 0.1 s earlier" {@attach hold(nudge('end', -0.1))}><Icon name="minus" size={18} /></button>
    <button class="btn nudge" type="button" aria-label="End 0.1 s later" {@attach hold(nudge('end', 0.1))}><Icon name="plus" size={18} /></button>
  </div>

  <div class="tools">
    <button class="btn" type="button" bind:this={splitBtn} onpointerdown={beforeSplit} onclick={() => split()}>
      <Icon name="split" size={18} />Split
    </button>
    <button class="btn" type="button" disabled={isLast} onclick={merge}><Icon name="merge" size={18} />Merge</button>
    <details class="more" bind:this={more}>
      <summary class="btn" aria-label="More actions"><Icon name="more" size={18} />More</summary>
      <div class="menu">
        <button class="btn" type="button" disabled={!playheadInside} onclick={() => (closeMore(), split({ time: t }))}>
          Split at playhead
        </button>
        <button class="btn" type="button" onclick={insertAfter}>Insert after</button>
        <button class="btn" type="button" onclick={duplicate}>Duplicate</button>
        <button class="btn" type="button" disabled={busy} onclick={retranslate}>Retranslate this line</button>
        <button class="btn danger" type="button" onclick={remove}>Delete</button>
      </div>
    </details>
  </div>
  <Waveform {editor} {block} {projectId} {seek} />
  {#if busy}
    <p class="muted status" aria-live="polite">Retranslating…</p>
  {/if}
  {#if error}
    <p class="err" role="alert">{error}</p>
  {/if}
</div>

<style>
  .be {
    display: grid;
    gap: var(--space-3);
    padding: var(--space-3);
    border-left: 4px solid var(--accent);
    background: var(--surface);
  }
  .head {
    display: flex;
    align-items: center;
    gap: var(--space-3);
  }
  .speaker-chip {
    flex: none;
    width: var(--target);
    height: var(--target);
    border: 0;
    border-radius: var(--radius-pill);
    color: var(--on-speaker);
    font-weight: 700;
    cursor: pointer;
  }
  .range {
    flex: 1;
    font-variant-numeric: tabular-nums;
  }
  .close {
    padding: 0;
  }
  .field {
    margin: 0;
  }
  .field > span:first-child {
    font-size: var(--text-sm);
    font-weight: 600;
  }
  .field textarea {
    resize: none;
    overflow: hidden;
    line-height: 1.35;
  }
  .err {
    color: var(--danger);
    font-size: var(--text-sm);
    margin: 0;
  }
  .timing {
    display: grid;
    grid-template-columns: auto auto 1fr auto auto;
    align-items: center;
    gap: var(--space-2);
  }
  .lbl {
    font-size: var(--text-sm);
    font-weight: 600;
    min-width: 2.5rem;
  }
  .time {
    font-variant-numeric: tabular-nums;
    min-width: 3.5rem;
  }
  .timing .btn {
    gap: var(--space-1);
    padding: 0 var(--space-3);
  }
  .nudge {
    width: 3rem;
    user-select: none;
    -webkit-user-select: none;
    -webkit-touch-callout: none;
    touch-action: manipulation;
  }
  .tools {
    position: relative; /* the More menu drops down over what follows */
    display: flex;
    gap: var(--space-2);
  }
  .tools > .btn,
  .more {
    flex: 1;
    min-width: 0;
  }
  .tools .btn {
    gap: var(--space-1);
    padding: 0 var(--space-2);
    white-space: nowrap;
  }
  .more summary {
    list-style: none;
    width: 100%;
  }
  .more summary::-webkit-details-marker {
    display: none;
  }
  .more[open] summary {
    background: var(--surface-2);
  }
  .menu {
    position: absolute;
    z-index: 4;
    top: calc(100% + var(--space-1));
    left: 0;
    right: 0;
    display: grid;
    gap: var(--space-2);
    padding: var(--space-2);
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-md);
    background: var(--surface-3);
    box-shadow: var(--shadow-2);
  }
  .menu .btn {
    justify-content: flex-start;
  }
  .danger {
    color: var(--danger);
  }
  .status {
    margin: 0;
  }
</style>
