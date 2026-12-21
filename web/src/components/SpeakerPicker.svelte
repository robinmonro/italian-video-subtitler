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
      <button class="btn" type="button" onclick={() => dlg.close()}>Close</button>
    </div>
    <ul class="opts">
      {#each speakers as s (s.id)}
        <li>
          <button class="btn opt" type="button" aria-pressed={block.speaker === s.id} onclick={() => pick(s.id)}>
            <span class="chip" style:background={s.color} aria-hidden="true">{initials(s)}</span>
            <span class="name">{s.name || s.id}</span>
            {#if block.speaker === s.id}<span class="tick"><Icon name="check" /></span>{/if}
          </button>
        </li>
      {/each}
      <li>
        <button class="btn opt" type="button" aria-pressed={block.speaker === null} onclick={() => pick(null)}>
          <span class="chip none" aria-hidden="true">–</span>
          <span class="name">No speaker (plain note)</span>
          {#if block.speaker === null}<span class="tick"><Icon name="check" /></span>{/if}
        </button>
      </li>
    </ul>
    <details class="more" bind:open={more}>
      <summary class="btn">More</summary>
      <div class="extras">
        <label class="check">
          <input type="checkbox" checked={following} onchange={(e) => setFollowing(e.currentTarget.checked)} />
          <span>Apply to following lines</span>
        </label>
        <p class="muted hint">Also changes later lines that have this line's current speaker.</p>
        <button class="btn" type="button" disabled={full} onclick={addNew}>New speaker…</button>
        {#if full}<p class="muted hint">Up to {MAX_SPEAKERS} speakers.</p>{/if}
      </div>
    </details>
  </div>
</dialog>

<style>
  .sheet {
    margin: auto auto 0;
    width: 100%;
    max-width: 34rem;
    max-height: 92dvh;
    padding: 0;
    border: 1px solid var(--border);
    border-bottom: 0;
    border-radius: var(--radius-lg) var(--radius-lg) 0 0;
    background: var(--surface-3);
    color: var(--text);
    overflow-y: auto;
    overscroll-behavior: contain;
  }
  .sheet::backdrop {
    background: var(--scrim);
  }
  .inner {
    display: grid;
    gap: var(--space-3);
    padding: var(--space-4);
    padding-bottom: max(var(--space-4), env(safe-area-inset-bottom));
  }
  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
  h2 {
    margin: 0;
    font-size: var(--text-lg);
  }
  .opts {
    display: grid;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }
  .opt {
    --press-scale: 1; /* full-width menu row */
    width: 100%;
    justify-content: flex-start;
    gap: var(--space-3);
    padding: var(--space-1) var(--space-3);
  }
  .opt[aria-pressed='true'] {
    border-color: var(--accent);
    background: var(--surface-2);
    font-weight: 600;
  }
  .chip {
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
  .chip.none {
    background: var(--surface-2);
    color: var(--text);
    border: 1px dashed var(--border);
  }
  .name {
    flex: 1;
    text-align: left;
  }
  .tick {
    display: inline-flex;
    color: var(--accent);
  }
  .more summary {
    list-style: none;
    width: 100%;
  }
  .more summary::-webkit-details-marker {
    display: none;
  }
  .extras {
    display: grid;
    gap: var(--space-2);
    padding-top: var(--space-2);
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
  .hint {
    margin: 0;
    font-size: var(--text-sm);
  }
</style>
