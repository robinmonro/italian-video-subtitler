<script lang="ts">
  // Speakers sheet (build step F10; docs/WEBSITE_PLAN.md §4), from the editor footer's
  // [Speakers] button: rename inline, preset swatches, "Custom" (<input type=color>), add (max
  // 6), remove (unused only, else "move their lines to…"). The overlay follows live; every
  // change is undoable (colour drags and name typing coalesce into one entry each).
  import { MAX_NAME, MAX_SPEAKERS, PALETTE, type Editor, type Speaker } from '../lib/editor.svelte';
  import { contrastWithWhite, initials, MIN_CONTRAST, PALETTE_NAMES } from '../lib/speakers';
  import Icon from './Icon.svelte';

  let { editor, onclose }: { editor: Editor; onclose: () => void } = $props();

  let dlg: HTMLDialogElement;
  /** Speaker whose removal needs a reassign choice, and that choice ('' = no speaker). */
  let removing: string | null = $state(null);
  let target = $state('');

  const speakers = $derived(editor.doc.speakers);
  const full = $derived(speakers.length >= MAX_SPEAKERS);

  $effect(() => {
    dlg.showModal();
    return () => {
      if (dlg.open) dlg.close();
    };
  });

  function onBackdrop(e: MouseEvent) {
    if (e.target === dlg) dlg.close();
  }

  function rename(s: Speaker, e: Event & { currentTarget: HTMLInputElement }) {
    if (e.currentTarget.value.trim()) editor.renameSpeaker(s.id, e.currentTarget.value, { coalesce: true });
  }
  /** On commit, show the stored (trimmed) name; an emptied field gets the old name back. */
  function commitName(s: Speaker, e: Event & { currentTarget: HTMLInputElement }) {
    e.currentTarget.value = s.name;
  }

  function startRemove(s: Speaker) {
    if (editor.speakerUses(s.id) === 0) {
      editor.deleteSpeaker(s.id);
      return;
    }
    removing = s.id;
    target = speakers.find((o) => o.id !== s.id)?.id ?? '';
  }

  function confirmRemove(id: string) {
    editor.deleteSpeaker(id, target || null);
    removing = null;
  }

  const ratio = (c: string) => contrastWithWhite(c);
  function linesUsing(id: string): string {
    const n = editor.speakerUses(id);
    return n === 1 ? '1 line uses this speaker.' : `${n} lines use this speaker.`;
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog
  bind:this={dlg}
  class="sheet"
  aria-labelledby="speakers-title"
  data-testid="speakers-sheet"
  onclose={onclose}
  onclick={onBackdrop}
>
  <div class="inner">
    <div class="head">
      <h2 id="speakers-title">Speakers</h2>
      <button class="btn" type="button" disabled={!editor.canUndo} onclick={() => editor.undo()}>Undo</button>
      <button class="btn" type="button" onclick={() => dlg.close()}>Close</button>
    </div>

    <ul class="rows">
      {#each speakers as s, n (s.id)}
        <li class="row" data-testid="speaker-row">
          <div class="line">
            <span class="chip" style:background={s.color} aria-hidden="true">{initials(s)}</span>
            <label class="name">
              <span class="visually-hidden">Name of speaker {n + 1}</span>
              <input
                type="text"
                value={s.name}
                maxlength={MAX_NAME}
                autocomplete="off"
                oninput={(e) => rename(s, e)}
                onchange={(e) => commitName(s, e)}
              />
            </label>
            <button
              class="btn remove"
              type="button"
              aria-label="Remove {s.name || s.id}"
              aria-expanded={editor.speakerUses(s.id) ? removing === s.id : undefined}
              onclick={() => (removing === s.id ? (removing = null) : startRemove(s))}>Remove</button
            >
          </div>

          <div class="swatches" role="group" aria-label="Colour for {s.name || s.id}">
            {#each PALETTE as c, k (c)}
              <button
                class="sw"
                type="button"
                style:background={c}
                aria-label={PALETTE_NAMES[k]}
                aria-pressed={s.color === c}
                onclick={() => editor.recolourSpeaker(s.id, c)}
                >{#if s.color === c}<Icon name="check" />{/if}</button
              >
            {/each}
            <label class={['custom', { on: !PALETTE.includes(s.color) }]}>
              <input
                type="color"
                value={s.color}
                aria-label="Custom colour for {s.name || s.id}"
                oninput={(e) => editor.recolourSpeaker(s.id, e.currentTarget.value, { coalesce: true })}
              />
              <span aria-hidden="true">Custom</span>
            </label>
          </div>

          {#if ratio(s.color) < MIN_CONTRAST}
            <p class="warn" data-testid="contrast-warning">
              Hard to read: white captions on this colour have a contrast of {ratio(s.color).toFixed(1)}:1. Pick a darker
              colour ({MIN_CONTRAST}:1 or more).
            </p>
          {/if}

          {#if removing === s.id}
            <div class="reassign">
              <p class="hint">{linesUsing(s.id)} Move its lines to:</p>
              <label class="field-inline">
                <span class="visually-hidden">Move lines to</span>
                <select bind:value={target}>
                  {#each speakers.filter((o) => o.id !== s.id) as o (o.id)}
                    <option value={o.id}>{o.name || o.id}</option>
                  {/each}
                  <option value="">No speaker (plain note)</option>
                </select>
                <span class="caret"><Icon name="chevron-down" size={16} /></span>
              </label>
              <button class="btn danger" type="button" onclick={() => confirmRemove(s.id)}>Move and remove</button>
            </div>
          {/if}
        </li>
      {/each}
    </ul>

    <button class="btn" type="button" disabled={full} onclick={() => editor.addSpeaker()}>Add speaker</button>
    {#if full}<p class="hint muted">Up to {MAX_SPEAKERS} speakers.</p>{/if}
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
    gap: var(--space-2);
  }
  h2 {
    flex: 1;
    margin: 0;
    font-size: var(--text-lg);
  }
  .rows {
    display: grid;
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
  }
  .row {
    display: grid;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
  }
  .line {
    display: flex;
    align-items: center;
    gap: var(--space-2);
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
  .name {
    flex: 1;
    min-width: 0;
  }
  .name input,
  select {
    width: 100%;
    min-height: var(--target);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-md);
    background: var(--bg);
  }
  .remove {
    padding: 0 var(--space-3);
  }
  .swatches {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }
  .sw {
    display: inline-grid;
    place-items: center;
    width: var(--target);
    height: var(--target);
    padding: 0;
    border: 2px solid transparent;
    border-radius: var(--radius-pill);
    color: var(--on-speaker);
    font-weight: 700;
    cursor: pointer;
  }
  .sw :global(.icon) {
    stroke-width: 2.5;
  }
  .sw[aria-pressed='true'],
  .custom.on input {
    outline: 3px solid var(--text);
    outline-offset: 2px;
  }
  .custom {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-sm);
    cursor: pointer;
  }
  .custom input {
    width: var(--target);
    height: var(--target);
    padding: 0;
    border: 1px solid var(--border);
    border-radius: var(--radius-pill);
    background: none;
    cursor: pointer;
  }
  .warn {
    margin: 0;
    color: var(--warn);
    font-size: var(--text-sm);
  }
  .reassign {
    display: grid;
    gap: var(--space-2);
  }
  .hint {
    margin: 0;
    font-size: var(--text-sm);
  }
  .field-inline {
    position: relative;
    display: block;
  }
  select {
    appearance: none; /* WebKit ignores the height of a native menulist */
    padding-right: 2.5rem;
  }
  .caret {
    position: absolute;
    right: var(--space-3);
    top: 50%;
    transform: translateY(-50%);
    display: inline-flex;
    pointer-events: none;
  }
  .danger {
    color: var(--danger);
  }
</style>
