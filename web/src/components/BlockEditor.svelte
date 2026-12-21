<script lang="ts">
  // Inline editor for one caption block (build steps F8, F9; docs/WEBSITE_PLAN.md §4;
  // polish plan P2.5). One raised surface: speaker chip + time range header, IT/EN as one
  // grouped field with the language label inside (auto-growing; IT shows markup errors but
  // never blocks typing), start/end Set-to-playhead and ±0.1 s (long-press repeats), Fine
  // timing (Waveform), then Split / Merge / More as quiet ghost actions.
  import { prefersReducedMotion } from 'svelte/motion';
  import { quintOut } from 'svelte/easing';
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
  let itRow: HTMLDivElement | undefined = $state();
  let splitBtn: HTMLButtonElement | undefined = $state();
  let moreWrap: HTMLDivElement | undefined = $state();
  let moreBtn: HTMLButtonElement | undefined = $state();
  let moreOpen = $state(false);
  let chipBtn: HTMLButtonElement | undefined = $state();
  let pickerOpen = $state(false);
  let busy = $state(false);
  let error = $state('');

  const speakerLabel = $derived(speaker ? speaker.name || speaker.id : 'No speaker');
  const dur = $derived((Math.round((block.end - block.start) * 10) / 10).toFixed(1));

  /** A motion token in ms (durations live in app.css; reduced motion shortens them there). */
  function ms(name: string, fallback: number): number {
    const v = parseFloat(getComputedStyle(document.documentElement).getPropertyValue(name));
    return Number.isFinite(v) ? v : fallback;
  }

  /** More menu: grows from its trigger (bottom-right), exits faster; reduced motion = fade. */
  function pop(_node: Element, { out = false }: { out?: boolean } = {}) {
    const still = prefersReducedMotion.current;
    return {
      duration: ms(out ? '--dur-fast' : '--dur-pop', out ? 120 : 180),
      easing: quintOut,
      css: (t: number) => (still ? `opacity: ${t}` : `opacity: ${t}; transform: scale(${0.96 + 0.04 * t})`),
    };
  }

  // The More menu closes on a press outside it or when focus leaves it.
  $effect(() => {
    if (!moreOpen) return;
    const away = (e: PointerEvent) => {
      if (!moreWrap?.contains(e.target as Node)) moreOpen = false;
    };
    document.addEventListener('pointerdown', away, true);
    return () => document.removeEventListener('pointerdown', away, true);
  });
  function onMoreFocusOut(e: FocusEvent) {
    const to = e.relatedTarget as Node | null;
    if (to && !moreWrap?.contains(to)) moreOpen = false;
  }

  // A markup error grows the IT field: keep the whole field clear of the sticky video.
  $effect(() => {
    if (!itError || !itRow) return;
    const r = itRow.getBoundingClientRect();
    const top = parseFloat(getComputedStyle(itRow).scrollMarginTop) || 0;
    if (r.top < top || r.bottom > innerHeight)
      itRow.scrollIntoView({ block: 'nearest', behavior: prefersReducedMotion.current ? 'auto' : 'smooth' });
  });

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

  /** CSS `field-sizing: content` grows the textareas natively; elsewhere JS fits them. */
  const nativeGrow = typeof CSS !== 'undefined' && CSS.supports?.('field-sizing', 'content');

  /** Fit a textarea's height to its content (CSSOM height: allowed by the CSP). */
  function fit(node: HTMLTextAreaElement | undefined) {
    if (nativeGrow || !node?.offsetWidth) return;
    node.style.height = 'auto';
    node.style.height = `${node.scrollHeight + node.offsetHeight - node.clientHeight}px`;
  }
  /** Attachment: re-fit on typing and on width changes. */
  function grow(node: HTMLTextAreaElement) {
    if (nativeGrow) return;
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
    moreOpen = false;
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
      error =
        e instanceof ApiError && e.status === 0
          ? 'Couldn’t retranslate: can’t reach the server. Check your connection, then try again.'
          : 'Couldn’t retranslate this line. Try again.';
    } finally {
      busy = false;
    }
  }

  function onkeydown(e: KeyboardEvent) {
    if (e.key !== 'Escape') return;
    e.preventDefault();
    if (moreOpen) {
      moreOpen = false;
      moreBtn?.focus();
    } else onclose(true);
  }
</script>

<svelte:document onfocusin={onDocFocus} />
<svelte:window onkeydown={onShortcut} />

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<div class="be" role="group" aria-label="Edit caption at {fmtTime(block.start)}" {onkeydown} data-testid="block-editor">
  <div class="head">
    <button
      class={['spk', { two: initials(speaker).length > 1 }]}
      type="button"
      bind:this={chipBtn}
      style:background-color={speaker?.color ?? 'var(--text-muted)'}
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
    <div class="when">
      <span class="range" data-testid="block-range">{fmtTime(block.start)} → {fmtTime(block.end)}</span>
      <span class="meta">{speakerLabel} · {dur}&nbsp;s</span>
    </div>
    <button class="btn btn-ghost btn-icon close" type="button" aria-label="Close editor" onclick={() => onclose(true)}
      ><Icon name="close" /></button
    >
  </div>

  <div class="texts">
    <div class="lang" bind:this={itRow}>
      <label for="be-it-{id}">Italian</label>
      <textarea
        id="be-it-{id}"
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
        <p class="field-err" id="it-err-{id}" data-testid="it-error"><Icon name="alert" size={16} />{itError}</p>
      {/if}
    </div>
    <div class="lang">
      <label for="be-en-{id}">English</label>
      <textarea
        id="be-en-{id}"
        bind:this={enArea}
        rows="1"
        value={block.en}
        lang="en"
        placeholder="English translation…"
        oninput={edit('en')}
        onblur={(e) => noteCaret('en', e.currentTarget)}
        {@attach grow}
      ></textarea>
    </div>
  </div>

  <div class="timing">
    <div class="edge">
      <span class="lbl">Start</span>
      <span class="time" data-testid="start-time">{fmtTime(block.start)}</span>
      <button class="btn btn-sm set" type="button" aria-label="Set start to playhead" onclick={setStart}
        ><Icon name="set-start" size={18} />Set</button
      >
      <div class="step">
        <button class="btn btn-ghost btn-sm btn-icon" type="button" aria-label="Start 0.1 s earlier" {@attach hold(nudge('start', -0.1))}
          ><Icon name="minus" size={18} /></button
        >
        <button class="btn btn-ghost btn-sm btn-icon" type="button" aria-label="Start 0.1 s later" {@attach hold(nudge('start', 0.1))}
          ><Icon name="plus" size={18} /></button
        >
      </div>
    </div>
    <div class="edge">
      <span class="lbl">End</span>
      <span class="time" data-testid="end-time">{fmtTime(block.end)}</span>
      <button class="btn btn-sm set" type="button" aria-label="Set end to playhead" onclick={setEnd}
        ><Icon name="set-end" size={18} />Set</button
      >
      <div class="step">
        <button class="btn btn-ghost btn-sm btn-icon" type="button" aria-label="End 0.1 s earlier" {@attach hold(nudge('end', -0.1))}
          ><Icon name="minus" size={18} /></button
        >
        <button class="btn btn-ghost btn-sm btn-icon" type="button" aria-label="End 0.1 s later" {@attach hold(nudge('end', 0.1))}
          ><Icon name="plus" size={18} /></button
        >
      </div>
    </div>
  </div>

  <Waveform {editor} {block} {projectId} {seek} />

  <div class="actions">
    <button class="btn btn-ghost btn-sm act" type="button" bind:this={splitBtn} onpointerdown={beforeSplit} onclick={() => split()}>
      <Icon name="split" size={18} />Split
    </button>
    <button class="btn btn-ghost btn-sm act" type="button" disabled={isLast} onclick={merge}><Icon name="merge" size={18} />Merge</button>
    <div class="more" bind:this={moreWrap} onfocusout={onMoreFocusOut}>
      <button
        class={['btn btn-ghost btn-sm act', { on: moreOpen }]}
        type="button"
        bind:this={moreBtn}
        aria-label="More actions"
        aria-expanded={moreOpen}
        aria-controls="be-more-{id}"
        onclick={() => (moreOpen = !moreOpen)}><Icon name="more" size={18} />More</button
      >
      {#if moreOpen}
        <div class="menu" id="be-more-{id}" in:pop out:pop={{ out: true }}>
          <button class="btn btn-ghost item" type="button" disabled={!playheadInside} onclick={() => (closeMore(), split({ time: t }))}>
            Split at playhead
          </button>
          <button class="btn btn-ghost item" type="button" onclick={insertAfter}>Insert after</button>
          <button class="btn btn-ghost item" type="button" onclick={duplicate}>Duplicate</button>
          <button class="btn btn-ghost item" type="button" disabled={busy} onclick={retranslate}>Retranslate this line</button>
          <hr />
          <button class="btn btn-ghost item danger" type="button" onclick={remove}>Delete</button>
        </div>
      {/if}
    </div>
  </div>
  {#if busy}
    <p class="note muted" aria-live="polite">Retranslating…</p>
  {/if}
  {#if error}
    <p class="note err" role="alert"><Icon name="alert" size={18} />{error}</p>
  {/if}
</div>

<style>
  /* One raised surface (no stripe, no nested boxes): white + contact shadow in light, a lighter
     step in dark. Sections are separated by space alone. */
  .be {
    display: grid;
    gap: var(--space-3);
    margin: var(--space-2) 0;
    padding: var(--space-2) var(--space-3) var(--space-2);
    border-radius: var(--radius-lg);
    background: var(--surface-3);
    box-shadow: var(--shadow-1);
  }
  @media (prefers-color-scheme: dark) {
    .be {
      /* Dark raises by lightness; shadows barely read, so a hairline marks the edge. */
      box-shadow: inset 0 0 0 1px var(--border);
    }
  }

  /* Header: chip · range over speaker/duration · close */
  .head {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    margin-inline-start: calc(-1 * var(--space-1)); /* the chip's hit area overhangs its circle */
  }
  /* 32 px circle inside a 44 px target (background clipped to the content box). */
  .spk {
    flex: none;
    width: var(--target);
    height: var(--target);
    padding: 6px;
    border: 0;
    border-radius: var(--radius-pill);
    background-clip: content-box;
    color: var(--on-speaker);
    font-size: var(--text-sm);
    font-weight: 700;
    line-height: 1;
    cursor: pointer;
  }
  .spk.two {
    font-size: var(--text-xs);
    letter-spacing: -0.02em;
  }
  .when {
    flex: 1;
    min-width: 0;
    display: grid;
    line-height: var(--leading-tight);
  }
  .range {
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }
  .meta {
    overflow: hidden;
    color: var(--text-muted);
    font-size: var(--text-sm);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    text-overflow: ellipsis;
  }
  .close {
    margin-inline-end: calc(-1 * var(--space-2));
    color: var(--text-muted);
  }

  /* IT + EN: one grouped field (the caption in two languages), label inside each half. */
  .texts {
    display: grid;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-md);
    background: var(--bg);
  }
  .lang {
    position: relative;
    border-radius: calc(var(--radius-md) - 1px);
    /* Focus and validation scrolls land clear of the header and the sticky video. */
    scroll-margin-top: calc(var(--header-h) + var(--sticky-h, 0px) + var(--space-3));
    scroll-margin-bottom: var(--space-3);
  }
  .lang + .lang {
    border-top: 1px solid var(--border);
    border-top-left-radius: 0;
    border-top-right-radius: 0;
  }
  .lang:first-child:not(:last-child) {
    border-bottom-left-radius: 0;
    border-bottom-right-radius: 0;
  }
  .lang:focus-within {
    box-shadow: inset 0 0 0 2px var(--focus);
  }
  .lang label {
    position: absolute;
    top: var(--space-2);
    left: var(--space-3);
    color: var(--text-muted);
    font-size: var(--text-xs);
    font-weight: 500;
    line-height: 1rem;
    pointer-events: none;
  }
  .lang:focus-within label {
    color: var(--accent);
  }
  .lang textarea {
    display: block;
    width: 100%;
    min-height: var(--target);
    margin: 0;
    padding: calc(var(--space-2) + 1rem + 2px) var(--space-3) var(--space-2);
    border: 0;
    border-radius: inherit;
    background: transparent;
    font-size: var(--text-md); /* ≥ 16 px: no iOS focus zoom */
    line-height: 1.4;
    resize: none;
    overflow: hidden;
    field-sizing: content;
  }
  .lang textarea:focus-visible {
    outline: none; /* the row draws the ring (inset, so the group's radius keeps it) */
  }
  .lang textarea::placeholder {
    color: var(--text-subtle);
  }
  .field-err {
    display: flex;
    align-items: flex-start;
    gap: var(--space-1);
    margin: 0;
    padding: 0 var(--space-3) var(--space-2);
    color: var(--danger);
    font-size: var(--text-sm);
  }
  .field-err :global(.icon) {
    margin-top: 1px;
  }

  /* Timing: "Start 0:03.0 [⇤ Set] [− +]"; two rows, side by side when the card is wide. */
  .timing {
    container-type: inline-size;
    display: grid;
    gap: var(--space-2);
  }
  .edge {
    display: grid;
    grid-template-columns: 2.5rem 1fr auto auto;
    align-items: center;
    gap: var(--space-2);
  }
  .lbl {
    color: var(--text-muted);
    font-size: var(--text-sm);
  }
  .time {
    font-weight: 500;
    font-variant-numeric: tabular-nums;
  }
  .set {
    gap: var(--space-1);
    padding-inline: var(--space-3) var(--space-4);
  }
  /* − + as one joined stepper on a tonal track */
  .step {
    display: flex;
    border-radius: var(--radius-md);
    background: var(--fill-1);
  }
  .step .btn {
    border-radius: var(--radius-md);
  }
  .step .btn:focus-visible {
    outline-offset: -2px;
  }
  @media (pointer: fine) {
    .step {
      border-radius: var(--radius-sm);
    }
    .step .btn {
      border-radius: var(--radius-sm);
    }
  }
  @container (min-width: 36rem) {
    .timing {
      grid-template-columns: 1fr 1fr;
      column-gap: var(--space-5);
    }
  }

  /* Structural actions: quiet ghost buttons; More (with Delete) at the far end. */
  .actions {
    display: flex;
    align-items: center;
    gap: var(--space-1);
    margin-inline: calc(-1 * var(--space-2)); /* ghost padding aligns icons with the text edge */
  }
  .act {
    gap: var(--space-2);
    padding-inline: var(--space-2) var(--space-3);
    color: var(--text-muted);
  }
  .act:not(:disabled):active,
  .act.on {
    color: var(--text);
  }
  @media (hover: hover) and (pointer: fine) {
    .act:not(:disabled):hover {
      color: var(--text);
    }
  }
  .act.on {
    background: var(--fill-1);
  }
  .more {
    position: relative;
    margin-inline-start: auto;
  }
  /* Opens upward from its trigger (always in view, near the thumb). */
  .menu {
    position: absolute;
    z-index: 4;
    right: 0;
    bottom: calc(100% + var(--space-1));
    display: grid;
    min-width: 13.5rem;
    padding: var(--space-1);
    border-radius: var(--radius-md);
    background: var(--surface-3);
    box-shadow: var(--shadow-2);
    transform-origin: bottom right;
  }
  @media (prefers-color-scheme: dark) {
    .menu {
      background: var(--surface-2); /* one step above the card it opens over */
    }
  }
  .menu .item {
    --press-scale: 1; /* menu row */
    justify-content: flex-start;
    min-height: 3rem; /* 48 px rows: still ≥ 44 px while the menu scales in */
    padding-inline: var(--space-3);
    border-radius: calc(var(--radius-md) - var(--space-1));
    font-weight: 400;
  }
  @media (pointer: fine) {
    .menu .item {
      min-height: 2.25rem;
    }
  }
  .menu hr {
    height: 1px;
    margin: var(--space-1) var(--space-2);
    border: 0;
    background: var(--border-subtle);
  }
  .danger {
    color: var(--danger);
  }

  .note {
    display: flex;
    align-items: flex-start;
    gap: var(--space-2);
    margin: 0;
    font-size: var(--text-sm);
  }
  .note.err {
    color: var(--danger);
  }
</style>
