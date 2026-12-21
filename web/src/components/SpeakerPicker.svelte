<script module lang="ts">
  // "Apply to following lines" is remembered for the browser session.
  const KEY = 'subtitler.speaker.following';
  function loadFollowing(): boolean {
    try {
      return sessionStorage.getItem(KEY) === '1';
    } catch {
      return false;
    }
  }
  function saveFollowing(v: boolean) {
    try {
      sessionStorage.setItem(KEY, v ? '1' : '0');
    } catch {
      /* private mode: in-memory only */
    }
  }
</script>

<script lang="ts">
  // Speaker picker (build step F10; docs/WEBSITE_PLAN.md §4): opened from the speaker chip in
  // BlockEditor. Tap a speaker to assign it to this line. "More" hides "Apply to following
  // lines" and "New speaker…". Every change is one undo entry.
  import { MAX_SPEAKERS, type Block, type Editor } from '../lib/editor.svelte';
  import { initials } from '../lib/speakers';
  import Icon from './Icon.svelte';

  let {
    editor,
    block,
    notify,
    onclose,
  }: {
    editor: Editor;
    block: Block;
    notify: (msg: string, undo?: boolean) => void;
    onclose: () => void;
  } = $props();

  let dlg: HTMLDialogElement;
  const initial = loadFollowing();
  let following = $state(initial);
  let more = $state(initial); // show the extras when "following" is on, so it's never a surprise

  const speakers = $derived(editor.doc.speakers);
  const full = $derived(speakers.length >= MAX_SPEAKERS);

  $effect(() => {
    dlg.showModal();
    return () => {
      if (dlg.open) dlg.close();
    };
  });

  function setFollowing(v: boolean) {
    following = v;
    saveFollowing(v);
  }

  function done(msg: string | null, rev: number) {
    dlg.close();
    if (msg && editor.revision !== rev) notify(msg);
  }

  function pick(id: string | null) {
    const rev = editor.revision;
    editor.setSpeaker(block.id, id, { applyToFollowing: following });
    done(following ? 'Speaker changed on following lines' : null, rev);
  }

  function addNew() {
    if (full) return;
    const rev = editor.revision;
    editor.addSpeaker(undefined, undefined, { block: block.id, applyToFollowing: following });
    done('New speaker added', rev);
  }

  function onBackdrop(e: MouseEvent) {
    if (e.target === dlg) dlg.close();
  }
  // Keep Escape from also closing the block editor around us (the dialog still cancels).
  function onkeydown(e: KeyboardEvent) {
    if (e.key === 'Escape') e.stopPropagation();
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog
  bind:this={dlg}
  class="sheet"
  aria-labelledby="spk-pick-title"
  data-testid="speaker-picker"
  onclose={onclose}
  onclick={onBackdrop}
  {onkeydown}
>
  <div class="inner">
    <div class="head">
      <h2 id="spk-pick-title">Speaker</h2>
      <button class="btn btn-ghost btn-icon close" type="button" aria-label="Close" onclick={() => dlg.close()}
        ><Icon name="close" /></button
      >
    </div>
    <ul class="opts">
      {#each speakers as s (s.id)}
        <li>
          <button class="btn btn-ghost opt" type="button" aria-pressed={block.speaker === s.id} onclick={() => pick(s.id)}>
            <span class={['spk', { two: initials(s).length > 1 }]} style:background-color={s.color} aria-hidden="true"
              >{initials(s)}</span
            >
            <span class="name">{s.name || s.id}</span>
            {#if block.speaker === s.id}<span class="tick"><Icon name="check" /></span>{/if}
          </button>
        </li>
      {/each}
      <li>
        <button class="btn btn-ghost opt" type="button" aria-pressed={block.speaker === null} onclick={() => pick(null)}>
          <span class="spk none" aria-hidden="true">–</span>
          <span class="name">No speaker (plain note)</span>
          {#if block.speaker === null}<span class="tick"><Icon name="check" /></span>{/if}
        </button>
      </li>
    </ul>
    <details class="more" bind:open={more}>
      <summary class="btn btn-ghost"><span class="disc"><Icon name="chevron-right" size={18} /></span>More options</summary>
      <div class="extras">
        <div>
          <label class="check">
            <input
              type="checkbox"
              checked={following}
              aria-describedby="spk-following-hint"
              onchange={(e) => setFollowing(e.currentTarget.checked)}
            />
            <span>Apply to following lines</span>
          </label>
          <p class="hint indent" id="spk-following-hint">Also changes later lines that have this line’s current speaker.</p>
        </div>
        <button class="btn new" type="button" disabled={full} onclick={addNew}><Icon name="plus" size={18} />New speaker…</button>
        {#if full}<p class="hint">Up to {MAX_SPEAKERS} speakers.</p>{/if}
      </div>
    </details>
  </div>
</dialog>

<style>
  /* Bottom sheet on phones, centred dialog from 768 px. Raised surface, no border. */
  .sheet {
    margin: auto auto 0;
    width: 100%;
    max-width: 34rem;
    max-height: 92dvh;
    padding: 0;
    border: 0;
    border-radius: var(--radius-lg) var(--radius-lg) 0 0;
    background: var(--surface-3);
    color: var(--text);
    box-shadow: var(--shadow-2);
    overflow-y: auto;
    overscroll-behavior: contain;
  }
  .sheet::backdrop {
    background: var(--scrim);
  }
  /* Enter: slides up from the bottom edge (drawer curve); reduced motion: fade (--motion 0
     zeroes the travel and turns the start opacity to 0). */
  .sheet[open] {
    transition:
      translate var(--dur-sheet) var(--ease-drawer),
      opacity var(--dur-sheet) var(--ease-out);
  }
  .sheet[open]::backdrop {
    transition: opacity var(--dur-sheet) var(--ease-out);
  }
  @starting-style {
    .sheet[open] {
      translate: 0 calc(100% * var(--motion));
      opacity: var(--motion);
    }
    .sheet[open]::backdrop {
      opacity: 0;
    }
  }
  @media (min-width: 768px) {
    .sheet {
      margin: auto;
      border-radius: var(--radius-lg);
    }
    .sheet[open] {
      transition:
        scale var(--dur-pop) var(--ease-out),
        opacity var(--dur-pop) var(--ease-out);
    }
    @starting-style {
      .sheet[open] {
        translate: none;
        scale: calc(1 - 0.04 * var(--motion));
        opacity: 0;
      }
    }
  }
  .inner {
    display: grid;
    gap: var(--space-2);
    padding: var(--space-3) var(--space-3) var(--space-4);
    padding-bottom: max(var(--space-4), env(safe-area-inset-bottom));
  }
  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding-inline-start: var(--space-2);
  }
  h2 {
    margin: 0;
    font-size: var(--text-lg);
  }
  .close {
    color: var(--text-muted);
    margin-inline-end: calc(-1 * var(--space-1));
  }
  .opts {
    display: grid;
    gap: 2px;
    margin: 0;
    padding: 0;
    list-style: none;
  }
  .opt {
    --press-scale: 1; /* full-width menu row */
    width: 100%;
    min-height: 3rem;
    justify-content: flex-start;
    gap: var(--space-3);
    padding: 0 var(--space-2);
    font-weight: 400;
  }
  .opt[aria-pressed='true'] {
    background: var(--accent-soft);
    font-weight: 600;
  }
  .spk {
    flex: none;
    display: inline-grid;
    place-items: center;
    width: 32px;
    height: 32px;
    border-radius: var(--radius-pill);
    color: var(--on-speaker);
    font-weight: 700;
    font-size: var(--text-sm);
  }
  .spk.two {
    font-size: var(--text-xs);
    letter-spacing: -0.02em;
  }
  .spk.none {
    background: transparent;
    color: var(--text-muted);
    border: 1.5px dashed var(--border-strong);
  }
  .name {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-align: left;
    text-overflow: ellipsis;
  }
  .tick {
    display: inline-flex;
    color: var(--accent);
  }
  .more {
    border-top: 1px solid var(--border-subtle);
    padding-top: var(--space-2);
  }
  .more summary {
    list-style: none;
    justify-content: flex-start;
    gap: var(--space-1);
    padding-inline: var(--space-1) var(--space-3);
    color: var(--text-muted);
  }
  .more summary::-webkit-details-marker {
    display: none;
  }
  .more[open] summary {
    color: var(--text);
  }
  .disc {
    display: inline-flex;
  }
  @media (prefers-reduced-motion: no-preference) {
    .disc {
      transition: rotate var(--dur) var(--ease-out);
    }
  }
  .more[open] .disc {
    rotate: 90deg;
  }
  .extras {
    display: grid;
    gap: var(--space-3);
    padding: 0 var(--space-2);
  }
  .check {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-height: var(--target);
    cursor: pointer;
  }
  .check input {
    flex: none;
    width: 1.375rem;
    height: var(--target);
    margin: 0;
    accent-color: var(--accent);
  }
  .indent {
    margin-top: calc(-1 * var(--space-2));
    padding-inline-start: calc(1.375rem + var(--space-3));
  }
  .hint {
    margin: 0;
    color: var(--text-muted);
    font-size: var(--text-sm);
  }
  .new {
    justify-self: start;
    gap: var(--space-2);
    padding-inline: var(--space-3) var(--space-4);
  }
</style>
