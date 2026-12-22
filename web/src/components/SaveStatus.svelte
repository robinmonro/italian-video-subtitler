<script lang="ts">
  // Autosave status for the editor toolbar (icon + short text, polite live region), and, with
  // `banner`, the offline notice / save error shown under the toolbar.
  import type { Autosave, SaveStatus } from '../lib/autosave.svelte';
  import Icon, { type IconName } from './Icon.svelte';

  let { autosave, banner = false }: { autosave: Autosave; banner?: boolean } = $props();

  const LABEL: Record<SaveStatus, string> = {
    saved: 'Saved',
    saving: 'Saving…',
    offline: 'Saved on this phone',
    error: 'Not saved',
    conflict: 'Not saved',
  };
  const ICON: Record<SaveStatus, IconName> = {
    saved: 'cloud-check',
    saving: 'cloud-up',
    offline: 'cloud-off',
    error: 'alert-circle',
    conflict: 'alert-circle',
  };
</script>

{#if !banner}
  <p class="state {autosave.status}" role="status" data-testid="save-status" data-state={autosave.status}>
    <Icon name={ICON[autosave.status]} size={18} /><span class="lbl">{LABEL[autosave.status]}</span>
  </p>
{:else if autosave.status === 'offline'}
  <p class="banner" data-testid="offline-banner">
    <Icon name="cloud-off" size={18} />
    <span>No connection. Your edits are saved on this phone and will be sent when you’re back online.</span>
  </p>
{:else if autosave.status === 'error'}
  <p class="banner bad" role="alert" data-testid="save-error">
    <Icon name="alert-circle" size={18} /><span>{autosave.message}</span>
  </p>
{/if}

<style>
  .state {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    min-width: 0;
    margin: 0;
    font-size: var(--text-sm);
    font-weight: 500;
    line-height: 1;
    white-space: nowrap;
    color: var(--text-muted);
  }
  .state :global(svg) {
    flex: none;
  }
  .lbl {
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .state.offline {
    color: var(--warn);
  }
  .state.error,
  .state.conflict {
    color: var(--danger);
  }
  /* Narrow phones: the offline banner explains, the icon alone marks the state. */
  @media (max-width: 479.98px) {
    .offline .lbl {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }
  }
  .banner {
    display: flex;
    align-items: flex-start;
    gap: var(--space-2);
    margin: 0 0 var(--space-3);
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--warn-soft);
    font-size: var(--text-sm);
    text-wrap: pretty;
  }
  .banner :global(svg) {
    flex: none;
    margin-top: 1px;
    color: var(--warn);
  }
  .banner.bad {
    background: var(--danger-soft);
  }
  .banner.bad :global(svg) {
    color: var(--danger);
  }
</style>
