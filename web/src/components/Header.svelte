<script lang="ts">
  import CostPill from './CostPill.svelte';
  import { router } from '../lib/router.svelte';

  const authed = $derived(router.route.name !== 'login');
</script>

<header class="bar">
  <a class="brand" href="#/videos">Italian Subtitler</a>
  {#if authed}
    <div class="right">
      <CostPill />
      <button class="btn name" type="button" aria-label="Name menu">Me ▾</button>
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
  }
  .right {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }
  .name {
    padding: 0 var(--space-3);
  }
</style>
