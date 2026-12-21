<script lang="ts">
  // Global undo/redo buttons for the editor. The Ctrl/⌘+Z, Ctrl/⌘+Shift+Z / Ctrl+Y keys are
  // in lib/shortcuts.ts (outside text fields; inside one the browser's own text undo applies
  // and still goes through the store).
  import type { Editor } from '../lib/editor.svelte';

  let { editor }: { editor: Editor } = $props();
</script>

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
  }
  .btn {
    padding: 0 var(--space-3);
    font-size: var(--text-sm);
  }
</style>
