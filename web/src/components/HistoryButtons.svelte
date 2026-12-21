<script lang="ts">
  // Global undo/redo for the editor (plus Ctrl/⌘+Z, Ctrl/⌘+Shift+Z / Ctrl+Y outside text
  // fields, where the browser's own text undo applies and still goes through the store).
  import type { Editor } from '../lib/editor.svelte';

  let { editor }: { editor: Editor } = $props();

  function onkeydown(e: KeyboardEvent) {
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
    const t = e.target;
    if (t instanceof HTMLTextAreaElement || (t instanceof HTMLInputElement && t.type !== 'range')) return;
    const k = e.key.toLowerCase();
    if (k === 'z' && !e.shiftKey) editor.undo();
    else if ((k === 'z' && e.shiftKey) || k === 'y') editor.redo();
    else return;
    e.preventDefault();
  }
</script>

<svelte:window {onkeydown} />

<div class="history" role="group" aria-label="Edit history">
  <button class="btn" type="button" disabled={!editor.canUndo} onclick={() => editor.undo()}>
    <span aria-hidden="true">↶</span> Undo
  </button>
  <button class="btn" type="button" disabled={!editor.canRedo} onclick={() => editor.redo()}>
    <span aria-hidden="true">↷</span> Redo
  </button>
</div>

<style>
  .history {
    display: flex;
    justify-content: flex-end;
    gap: var(--space-2);
    padding-top: var(--space-1);
  }
  .btn {
    padding: 0 var(--space-3);
    font-size: var(--text-sm);
  }
</style>
