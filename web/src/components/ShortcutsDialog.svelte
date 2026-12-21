<script lang="ts">
  // "?" — list of desktop keyboard shortcuts (F14). Modal <dialog>: Escape or Close shuts it,
  // and the editor puts focus back where it was.
  import { shortcutList } from '../lib/shortcuts';

  let { onclose }: { onclose: () => void } = $props();

  let dlg: HTMLDialogElement;
  const rows = shortcutList();

  $effect(() => {
    dlg.showModal();
    return () => {
      if (dlg.open) dlg.close();
    };
  });

  function onBackdrop(e: MouseEvent) {
    if (e.target === dlg) dlg.close();
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog
  bind:this={dlg}
  class="keys"
  aria-labelledby="keys-title"
  data-testid="shortcuts-dialog"
  {onclose}
  onclick={onBackdrop}
>
  <div class="head">
    <h2 id="keys-title">Keyboard shortcuts</h2>
    <button class="btn" type="button" onclick={() => dlg.close()}>Close</button>
  </div>
  <dl>
    {#each rows as r (r.label)}
      <dt>
        {#each r.keys as k, i (k)}{#if i}<span class="or"> or </span>{/if}<kbd>{k}</kbd>{/each}
      </dt>
      <dd>{r.label}</dd>
    {/each}
  </dl>
  <p class="muted note">Space, K, J, L and the bracket keys do nothing while you type in a text box.</p>
</dialog>

<style>
  .keys {
    width: min(34rem, calc(100vw - 2 * var(--space-4)));
    max-height: 90dvh;
    padding: var(--space-5);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface-3);
    color: var(--text);
    overflow-y: auto;
  }
  .keys::backdrop {
    background: var(--scrim);
  }
  .head {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    margin-bottom: var(--space-3);
  }
  h2 {
    flex: 1;
    margin: 0;
    font-size: var(--text-lg);
  }
  dl {
    display: grid;
    grid-template-columns: max-content 1fr;
    gap: var(--space-2) var(--space-4);
    margin: 0 0 var(--space-4);
  }
  dt {
    white-space: nowrap;
  }
  dd {
    margin: 0;
  }
  kbd {
    display: inline-block;
    min-width: 1.6em;
    padding: 0 var(--space-2);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    font-family: var(--font-mono);
    font-size: var(--text-sm);
    text-align: center;
  }
  .or,
  .note {
    font-size: var(--text-sm);
  }
  .note {
    margin: 0;
  }
</style>
