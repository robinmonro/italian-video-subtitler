<script lang="ts">
  // Autosave status line for the editor header, plus the offline banner and save errors.
  import type { Autosave, SaveStatus } from '../lib/autosave.svelte';

  let { autosave }: { autosave: Autosave } = $props();

  const LABEL: Record<SaveStatus, string> = {
    saved: 'Saved',
    saving: 'Saving…',
    offline: 'Saved on this phone',
    error: 'Not saved',
    conflict: 'Not saved',
  };
</script>

<div class="savebar">
  <p class="state {autosave.status}" role="status" data-testid="save-status" data-state={autosave.status}>
    {LABEL[autosave.status]}
  </p>
  {#if autosave.status === 'offline'}
    <p class="banner" data-testid="offline-banner">
      No connection. Your edits are saved on this phone and will be sent when you're back online.
    </p>
  {:else if autosave.status === 'error'}
    <p class="banner bad" role="alert" data-testid="save-error">{autosave.message}</p>
  {/if}
</div>

<style>
  .savebar {
    display: grid;
    gap: var(--space-1);
    padding: var(--space-1) 0;
  }
  .state {
    margin: 0;
    justify-self: end;
    font-size: var(--text-sm);
    color: var(--text-muted);
  }
  .state.offline {
    color: var(--warn);
  }
  .state.error,
  .state.conflict {
    color: var(--danger);
  }
  .banner {
    margin: 0;
    padding: var(--space-2) var(--space-3);
    font-size: var(--text-sm);
    border: 1px solid var(--warn);
    border-radius: var(--radius-sm);
    background: var(--surface);
  }
  .banner.bad {
    border-color: var(--danger);
  }
</style>
