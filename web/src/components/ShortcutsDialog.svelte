<script lang="ts">
  // "?" — list of desktop keyboard shortcuts (F14). A modal Sheet: Escape or Close shuts it,
  // and the editor puts focus back where it was.
  import { shortcutList } from '../lib/shortcuts';
  import Sheet from './Sheet.svelte';

  let { onclose }: { onclose: () => void } = $props();

  const rows = shortcutList();
</script>

<Sheet title="Keyboard shortcuts" titleId="keys-title" testid="shortcuts-dialog" {onclose}>
  <dl>
    {#each rows as r (r.label)}
      <div class="row">
        <dt>{r.label}</dt>
        <dd>
          {#each r.keys as k, i (k)}{#if i}<span class="or">or</span>{/if}<kbd>{k}</kbd>{/each}
        </dd>
      </div>
    {/each}
  </dl>
  <p class="note">Space, K, J, L and the bracket keys do nothing while you type in a text box.</p>
</Sheet>

<style>
  dl {
    margin: 0 0 var(--space-4);
  }
  .row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-4);
    min-height: 2.25rem;
  }
  .row + .row {
    border-top: 1px solid var(--border-subtle);
  }
  dt {
    min-width: 0;
  }
  dd {
    display: flex;
    align-items: center;
    gap: var(--space-1);
    margin: 0;
    white-space: nowrap;
  }
  kbd {
    min-width: 1.75em;
    font-size: var(--text-sm);
    line-height: 1.6;
  }
  .or {
    padding: 0 var(--space-1);
    color: var(--text-subtle);
    font-size: var(--text-xs);
  }
  .note {
    margin: 0;
    color: var(--text-muted);
    font-size: var(--text-sm);
  }
</style>
