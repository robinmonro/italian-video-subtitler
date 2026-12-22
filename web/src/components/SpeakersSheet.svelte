<script lang="ts">
  // Speakers sheet (build step F10; docs/WEBSITE_PLAN.md §4), from the editor footer's
  // [Speakers] button: rename inline, preset swatches, "Custom" (<input type=color>), add (max
  // 6), remove (unused only, else "move their lines to…"). The overlay follows live; every
  // change is undoable (colour drags and name typing coalesce into one entry each).
  import { MAX_NAME, MAX_SPEAKERS, PALETTE, type Editor, type Speaker } from '../lib/editor.svelte';
  import { contrastWithWhite, initials, MIN_CONTRAST, PALETTE_NAMES } from '../lib/speakers';
  import Icon from './Icon.svelte';
  import Sheet from './Sheet.svelte';

  let { editor, onclose }: { editor: Editor; onclose: () => void } = $props();

  /** Speaker whose removal needs a reassign choice, and that choice ('' = no speaker). */
  let removing: string | null = $state(null);
  let target = $state('');

  const speakers = $derived(editor.doc.speakers);
  const full = $derived(speakers.length >= MAX_SPEAKERS);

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
  const isCustom = (c: string) => !PALETTE.includes(c);
  function linesUsing(id: string): string {
    const n = editor.speakerUses(id);
    return n === 1 ? '1 line uses this speaker.' : `${n} lines use this speaker.`;
  }
</script>

<Sheet title="Speakers" titleId="speakers-title" testid="speakers-sheet" {onclose}>
  {#snippet actions()}
    <button
      class="btn btn-ghost btn-icon"
      type="button"
      aria-label="Undo"
      disabled={!editor.canUndo}
      onclick={() => editor.undo()}><Icon name="undo" /></button
    >
  {/snippet}

  <ul class="rows">
    {#each speakers as s, n (s.id)}
      <li class="row" data-testid="speaker-row">
        <span class={['chip', { two: initials(s).length > 1 }]} style:background={s.color} aria-hidden="true"
          >{initials(s)}</span
        >
        <label class="name">
          <span class="visually-hidden">Name of speaker {n + 1}</span>
          <input
            type="text"
            value={s.name}
            maxlength={MAX_NAME}
            autocomplete="off"
            spellcheck="false"
            oninput={(e) => rename(s, e)}
            onchange={(e) => commitName(s, e)}
          />
        </label>
        <button
          class="btn btn-ghost btn-sm remove"
          type="button"
          aria-label="Remove {s.name || s.id}"
          aria-expanded={editor.speakerUses(s.id) ? removing === s.id : undefined}
          onclick={() => (removing === s.id ? (removing = null) : startRemove(s))}>Remove</button
        >

        <div class="swatches" role="group" aria-label="Colour for {s.name || s.id}">
          {#each PALETTE as c, k (c)}
            <button
              class="sw"
              type="button"
              style:--c={c}
              aria-label={PALETTE_NAMES[k]}
              aria-pressed={s.color === c}
              onclick={() => editor.recolourSpeaker(s.id, c)}
            >
              <span class="dot">{#if s.color === c}<Icon name="check" size={18} />{/if}</span>
            </button>
          {/each}
          <!-- Custom colour: the same circle as the presets; the colour input covers it (opacity 0)
               so a tap opens the system picker. -->
          <label class={['sw', 'custom', { on: isCustom(s.color) }]} style:--c={s.color}>
            <input
              type="color"
              value={s.color}
              aria-label="Custom colour for {s.name || s.id}"
              oninput={(e) => editor.recolourSpeaker(s.id, e.currentTarget.value, { coalesce: true })}
            />
            <span class="dot" aria-hidden="true"><Icon name={isCustom(s.color) ? 'check' : 'plus'} size={18} /></span>
          </label>
        </div>

        {#if ratio(s.color) < MIN_CONTRAST}
          <p class="warn" data-testid="contrast-warning">
            <Icon name="alert-circle" size={18} />
            <span>
              Hard to read: white captions on this colour have a contrast of {ratio(s.color).toFixed(1)}:1. Pick a
              darker colour ({MIN_CONTRAST}:1 or more).
            </span>
          </p>
        {/if}

        {#if removing === s.id}
          <div class="reassign">
            <p class="hint">{linesUsing(s.id)} Move its lines to:</p>
            <div class="reassign-row">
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
              <button class="btn btn-danger" type="button" onclick={() => confirmRemove(s.id)}>Move and remove</button>
            </div>
          </div>
        {/if}
      </li>
    {/each}
  </ul>

  {#snippet footer()}
    <button class="btn btn-block" type="button" disabled={full} onclick={() => editor.addSpeaker()}>
      <Icon name="plus" size={18} />Add speaker
    </button>
    {#if full}<p class="hint muted full">Up to {MAX_SPEAKERS} speakers.</p>{/if}
  {/snippet}
</Sheet>

<style>
  .rows {
    margin: 0;
    padding: 0;
    list-style: none;
  }
  /* chip | name | remove; swatches and messages span the row. The chip column is one target
     wide, so the chip sits centred over the first swatch. */
  .row {
    display: grid;
    grid-template-columns: var(--target) minmax(0, 1fr) auto;
    align-items: center;
    gap: var(--space-2) var(--space-2);
    padding: var(--space-4) 0;
  }
  .row:first-child {
    padding-top: 0;
  }
  .row + .row {
    border-top: 1px solid var(--border-subtle);
  }
  .chip {
    justify-self: center;
    display: inline-grid;
    place-items: center;
    width: 32px;
    height: 32px;
    border-radius: var(--radius-pill);
    color: var(--on-speaker);
    font-weight: 700;
    font-size: var(--text-sm);
  }
  .chip.two {
    font-size: var(--text-xs);
    letter-spacing: -0.02em;
  }
  .name {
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
    text-overflow: ellipsis;
  }
  .remove {
    padding: 0 var(--space-2);
    color: var(--danger);
  }

  .swatches {
    grid-column: 1 / -1;
    display: flex;
    flex-wrap: wrap;
  }
  .sw {
    --press-scale: 0.9;
    position: relative;
    display: inline-grid;
    place-items: center;
    width: var(--target);
    height: var(--target);
    padding: 0;
    border: 0;
    border-radius: var(--radius-pill);
    background: none;
    color: var(--on-speaker);
    cursor: pointer;
  }
  .sw:focus-visible,
  .custom:has(input:focus-visible) {
    outline: 2px solid var(--focus);
    outline-offset: 0;
  }
  .dot {
    display: grid;
    place-items: center;
    width: 32px;
    height: 32px;
    border-radius: var(--radius-pill);
    background: var(--c);
    transition: box-shadow var(--dur-fast) var(--ease);
  }
  .dot :global(.icon) {
    stroke-width: 2.5;
  }
  /* Selected: a check plus a neutral ring (not the focus colour; a ring in the swatch's own
     colour vanishes for dark swatches on the dark sheet). */
  .sw[aria-pressed='true'] .dot,
  .custom.on .dot {
    box-shadow:
      0 0 0 2px var(--surface-3),
      0 0 0 4px var(--text);
  }
  .custom:not(.on) .dot {
    background: transparent;
    box-shadow: inset 0 0 0 1.5px var(--border-strong);
    color: var(--text-muted);
  }
  .custom input {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    margin: 0;
    padding: 0;
    border: 0;
    opacity: 0;
    cursor: pointer;
  }

  .warn {
    grid-column: 1 / -1;
    display: flex;
    gap: var(--space-2);
    margin: 0;
    color: var(--warn);
    font-size: var(--text-sm);
  }
  .warn :global(.icon) {
    flex: none;
    margin-top: 1px;
  }
  .reassign {
    grid-column: 1 / -1;
    display: grid;
    gap: var(--space-2);
  }
  .reassign-row {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }
  .hint {
    margin: 0;
    font-size: var(--text-sm);
  }
  .full {
    margin-top: var(--space-2);
    text-align: center;
  }
  .field-inline {
    position: relative;
    flex: 1 1 12rem;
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
    translate: 0 -50%;
    display: inline-flex;
    color: var(--text-muted);
    pointer-events: none;
  }
</style>
