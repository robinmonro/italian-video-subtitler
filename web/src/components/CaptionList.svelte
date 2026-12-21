<script lang="ts">
  // STUB (build step F6): placeholder caption list so the editor shell is usable.
  // The real list (follow playback, block tools, speakers, undo toasts) replaces this.
  // Tapping a block selects it, seeks there and shows plain IT/EN textareas.
  import type { Editor, Field } from '../lib/editor.svelte';
  import { fmtTime } from '../lib/overlay';
  import type { Player } from '../lib/player.svelte';

  let { editor, player, selected = $bindable(null) }: { editor: Editor; player: Player; selected?: string | null } =
    $props();

  const initial = (id: string) => editor.doc.speakers.find((s) => s.id === id)?.name.slice(0, 1) ?? id;
  const color = (id: string) => editor.doc.speakers.find((s) => s.id === id)?.color ?? '#555';

  function pick(id: string, start: number) {
    selected = selected === id ? null : id;
    player.seek(start);
  }
  const edit = (id: string, field: Field) => (e: Event & { currentTarget: HTMLTextAreaElement }) =>
    editor.setText(id, field, e.currentTarget.value);
</script>

<ol class="blocks" data-testid="caption-list">
  {#each editor.doc.blocks as b, i (b.id)}
    <li class={["block", { active: i === editor.activeIndex }]} aria-current={i === editor.activeIndex ? 'true' : undefined}>
      <button class="row" type="button" aria-expanded={selected === b.id} onclick={() => pick(b.id, b.start)}>
        <span class="chip" style:background={color(b.speaker)}>{initial(b.speaker)}</span>
        <span class="when">{fmtTime(b.start)}</span>
        <span class="text">{b.it}<br /><span class="muted">{b.en}</span></span>
      </button>
      {#if selected === b.id}
        <div class="edit">
          <label class="field">
            <span>Italian</span>
            <textarea rows="2" value={b.it} oninput={edit(b.id, 'it')}></textarea>
          </label>
          <label class="field">
            <span>English</span>
            <textarea rows="2" value={b.en} oninput={edit(b.id, 'en')}></textarea>
          </label>
        </div>
      {/if}
    </li>
  {/each}
</ol>

<style>
  .blocks {
    list-style: none;
    padding: 0;
    margin: 0 0 var(--space-4);
  }
  .block {
    border-bottom: 1px solid var(--border);
    border-left: 4px solid transparent;
  }
  .block.active {
    border-left-color: var(--accent);
    background: var(--surface);
  }
  .row {
    display: flex;
    gap: var(--space-2);
    align-items: flex-start;
    width: 100%;
    min-height: var(--target);
    padding: var(--space-3);
    border: 0;
    background: none;
    color: inherit;
    font: inherit;
    text-align: left;
    cursor: pointer;
  }
  .chip {
    flex: none;
    display: inline-grid;
    place-items: center;
    width: 28px;
    height: 28px;
    border-radius: var(--radius-pill);
    color: #fff;
    font-weight: 700;
    font-size: var(--text-sm);
  }
  .when {
    flex: none;
    font-variant-numeric: tabular-nums;
    padding-top: 0.2em;
    font-size: var(--text-sm);
  }
  .text {
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .edit {
    padding: 0 var(--space-3) var(--space-3);
  }
  .edit textarea {
    font: inherit;
    resize: vertical;
  }
</style>
