<script lang="ts">
  // Global undo/redo icon buttons for the editor toolbar. The Ctrl/⌘+Z, Ctrl/⌘+Shift+Z / Ctrl+Y
  // keys are in lib/shortcuts.ts (outside text fields; inside one the browser's own text undo
  // applies and still goes through the store). `data-tip`/`data-kbd` feed the editor's tooltip.
  import type { Editor } from '../lib/editor.svelte';
  import { shortcutList } from '../lib/shortcuts';
  import Icon from './Icon.svelte';

  let { editor }: { editor: Editor } = $props();

  const rows = shortcutList();
  const undoKeys = rows.find((r) => r.label.startsWith('Undo'))?.keys[0] ?? '';
  const redoKeys = rows.find((r) => r.label === 'Redo')?.keys[0] ?? '';
</script>

<div class="history" role="group" aria-label="Edit history">
  <button
    class="btn btn-ghost btn-icon btn-sm"
    type="button"
    aria-label="Undo"
    aria-keyshortcuts="Control+Z Meta+Z"
    data-tip="Undo"
    data-kbd={undoKeys}
    disabled={!editor.canUndo}
    onclick={() => editor.undo()}
  >
    <Icon name="undo" />
  </button>
  <button
    class="btn btn-ghost btn-icon btn-sm"
    type="button"
    aria-label="Redo"
    aria-keyshortcuts="Control+Shift+Z Meta+Shift+Z Control+Y"
    data-tip="Redo"
    data-kbd={redoKeys}
    disabled={!editor.canRedo}
    onclick={() => editor.redo()}
  >
    <Icon name="redo" />
  </button>
</div>

<style>
  .history {
    display: flex;
    gap: 2px;
  }
</style>
