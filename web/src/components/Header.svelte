<script lang="ts">
  import { session } from '../lib/session.svelte';
  import Icon from './Icon.svelte';

  let menu = $state<HTMLDetailsElement>();
  let busy = $state(false);

  function close() {
    if (menu) menu.open = false;
  }

  function onWindowClick(e: MouseEvent) {
    if (menu?.open && !menu.contains(e.target as Node)) close();
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Escape' && menu?.open) {
      close();
      menu.querySelector('summary')?.focus();
    }
  }

  async function logout() {
    busy = true;
    close();
    try {
      await session.logout();
    } finally {
      busy = false;
    }
  }
</script>

<svelte:window onclick={onWindowClick} onkeydown={onKey} />

<header class="bar">
  <a class="brand" href="#/videos">Italian Subtitler</a>
  {#if session.status === 'authed' && session.name}
    <div class="right">
      <details class="menu" bind:this={menu}>
        <summary class="btn" aria-label="Account: {session.name}">
          <span class="who">{session.name}</span>
          <Icon name="chevron-down" size={16} />
        </summary>
        <div class="panel">
          <a class="btn btn-block" href="#/name" onclick={close}>Change name</a>
          <button class="btn btn-block" type="button" onclick={logout} disabled={busy}>Log out</button>
        </div>
      </details>
    </div>
  {/if}
</header>

<style>
  .bar {
    position: sticky;
    top: 0;
    z-index: 10;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    min-height: var(--header-h);
    padding: 0 var(--space-4);
    padding-top: env(safe-area-inset-top);
    background: var(--bg);
    border-bottom: 1px solid var(--border);
  }
  .brand {
    font-weight: 700;
    color: var(--text);
    text-decoration: none;
    min-height: var(--target);
    display: inline-flex;
    align-items: center;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .right {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-width: 0;
  }
  .menu {
    position: relative;
  }
  .menu summary {
    list-style: none;
    gap: var(--space-1);
    padding: 0 var(--space-2) 0 var(--space-3);
    max-width: 9rem;
  }
  .menu summary::-webkit-details-marker {
    display: none;
  }
  .who {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .panel {
    position: absolute;
    right: 0;
    top: calc(100% + var(--space-1));
    display: grid;
    gap: var(--space-2);
    min-width: 11rem;
    padding: var(--space-2);
    background: var(--surface-3);
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-md);
    box-shadow: var(--shadow-2);
  }
</style>
