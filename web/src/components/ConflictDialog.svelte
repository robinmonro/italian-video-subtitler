<script lang="ts">
  // 409 on save: "keep mine / take theirs". A modal <dialog> (showModal traps focus);
  // Escape does not close it, a choice is required.
  import type { Autosave } from '../lib/autosave.svelte';

  let { autosave }: { autosave: Autosave } = $props();

  let dialog: HTMLDialogElement | undefined = $state();
  const open = $derived(autosave.status === 'conflict');

  $effect(() => {
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    else if (!open && dialog.open) dialog.close();
  });

  function oncancel(e: Event) {
    e.preventDefault();
  }

  // Chromium lets a repeated Escape close the dialog anyway; reopen until the user chooses.
  function onclose() {
    if (autosave.status === 'conflict') dialog?.showModal();
  }
</script>

<dialog
  bind:this={dialog}
  class="conflict"
  aria-labelledby="conflict-title"
  aria-describedby="conflict-desc"
  data-testid="conflict-dialog"
  {oncancel}
  {onclose}
>
  <h2 id="conflict-title">This video was changed elsewhere</h2>
  <p id="conflict-desc">
    The captions were saved from another tab or device since you opened them. Keep your version
    (it replaces theirs), or take theirs (your recent changes here are dropped and undo is cleared).
  </p>
  <div class="choices">
    <button class="btn" type="button" onclick={() => autosave.takeTheirs()}>Take theirs</button>
    <button class="btn btn-primary" type="button" onclick={() => autosave.keepMine()}>Keep mine</button>
  </div>
</dialog>

<style>
  .conflict {
    max-width: min(28rem, calc(100vw - 2 * var(--space-4)));
    padding: var(--space-5);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface-3);
    color: var(--text);
  }
  .conflict::backdrop {
    background: var(--scrim);
  }
  h2 {
    margin-top: 0;
    font-size: var(--text-lg);
  }
  .choices {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    gap: var(--space-3);
  }
</style>
