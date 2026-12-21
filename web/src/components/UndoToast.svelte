<script lang="ts">
  // "Split · Undo" toast (6 s) after structural edits. The live region is always in the DOM
  // so screen readers announce new messages. Hidden early once anything else changes the
  // undo stack (another edit or a global undo), so its Undo always undoes what it names.
  import type { Editor } from '../lib/editor.svelte';
  import Icon from './Icon.svelte';

  const TOAST_MS = 6000;

  let { editor }: { editor: Editor } = $props();

  let message = $state('');
  let undoable = $state(false);
  let depth = -1;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let hovering = false;

  /** Show `msg`; with `undo`, the toast offers to undo the command just run. */
  export function show(msg: string, undo = true) {
    message = msg;
    undoable = undo;
    depth = editor.undoDepth;
    arm();
  }

  function arm() {
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (!hovering) message = '';
    }, TOAST_MS);
  }

  function hide() {
    clearTimeout(timer);
    message = '';
  }

  $effect(() => {
    if (undoable && message && editor.undoDepth !== depth) hide();
  });
  $effect(() => () => clearTimeout(timer));

  function undo() {
    editor.undo();
    hide();
  }
</script>

<div class="region" aria-live="polite" data-testid="undo-toast">
  {#if message}
    <div
      class="toast"
      role="group"
      aria-label="Notice"
      onpointerenter={() => (hovering = true)}
      onpointerleave={() => {
        hovering = false;
        arm();
      }}
      onfocusin={() => (hovering = true)}
      onfocusout={() => {
        hovering = false;
        arm();
      }}
    >
      <span class="msg">{message}</span>
      {#if undoable}
        <button class="btn undo" type="button" onclick={undo}>Undo</button>
      {/if}
      <button class="btn close" type="button" aria-label="Dismiss" onclick={hide}><Icon name="close" /></button>
    </div>
  {/if}
</div>

<style>
  .region {
    position: fixed;
    left: 50%;
    bottom: max(var(--space-4), env(safe-area-inset-bottom));
    transform: translateX(-50%);
    z-index: 20;
    width: min(28rem, calc(100% - 2 * var(--space-4)));
    pointer-events: none;
  }
  .toast {
    pointer-events: auto;
    display: flex;
    align-items: center;
    gap: var(--space-2);
    padding: var(--space-1) var(--space-1) var(--space-1) var(--space-4);
    border-radius: var(--radius-md);
    background: var(--text);
    color: var(--bg);
    box-shadow: 0 4px 16px rgb(0 0 0 / 0.25);
  }
  .msg {
    flex: 1;
  }
  .toast .btn {
    background: transparent;
    border-color: transparent;
    color: inherit;
  }
  .close {
    padding: 0;
  }
  .undo {
    font-weight: 700;
    text-decoration: underline;
  }
</style>
