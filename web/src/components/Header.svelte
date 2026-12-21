<script lang="ts">
  import { session } from '../lib/session.svelte';
  import Icon from './Icon.svelte';
  import Logo from './Logo.svelte';

  let menu = $state<HTMLDetailsElement>();
  let busy = $state(false);
  // The hairline under the header shows only once the page has scrolled (passive listener;
  // reading scrollY doesn't force layout, and the state only changes at the threshold).
  let scrolled = $state(false);

  $effect(() => {
    const update = () => (scrolled = window.scrollY > 0);
    update();
    window.addEventListener('scroll', update, { passive: true });
    return () => window.removeEventListener('scroll', update);
  });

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

<header class={['bar', { scrolled }]}>
  <div class="inner">
    <a class="brand" href="#/videos">
      <Logo size={24} />
      <span class="wordmark">Italian Subtitler</span>
    </a>
    {#if session.status === 'authed' && session.name}
      <details class="menu" bind:this={menu}>
        <summary class="btn btn-ghost" aria-label="Account: {session.name}">
          <span class="who">{session.name}</span>
          <Icon name="chevron-down" size={16} />
        </summary>
        <div class="panel">
          <a class="btn btn-ghost btn-block item" href="#/name" onclick={close}>Change name</a>
          <button class="btn btn-ghost btn-block item" type="button" onclick={logout} disabled={busy}>
            Log out
          </button>
        </div>
      </details>
    {/if}
  </div>
</header>

<style>
  /* Sticky, translucent, slim (--header-h). The inner row uses the same max-width and side
     padding as .page (app.css) so the wordmark and the menu line up with the content edge at
     every breakpoint: keep the two in step. */
  .bar {
    position: sticky;
    top: 0;
    z-index: 10;
    padding-top: env(safe-area-inset-top);
    background: var(--bg);
    border-bottom: 1px solid transparent;
    transition: border-color var(--dur) var(--ease);
  }
  @supports ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px))) {
    .bar {
      background: color-mix(in oklch, var(--bg) 80%, transparent);
      -webkit-backdrop-filter: saturate(1.6) blur(16px);
      backdrop-filter: saturate(1.6) blur(16px);
    }
  }
  .bar.scrolled {
    border-bottom-color: var(--border);
  }
  .inner {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    height: calc(var(--header-h) - 1px);
    max-width: var(--content-max);
    margin-inline: auto;
    padding-inline: max(var(--space-4), env(safe-area-inset-left)) max(var(--space-4), env(safe-area-inset-right));
  }
  @media (min-width: 768px) {
    .inner {
      padding-inline: var(--space-5);
    }
  }
  @media (min-width: 1200px) {
    .inner {
      padding-inline: var(--space-6);
    }
  }
  .brand {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-width: 0;
    min-height: var(--target);
    color: var(--text);
    text-decoration: none;
    border-radius: var(--radius-sm);
  }
  .wordmark {
    font-family: var(--font-display);
    font-size: var(--text-md);
    font-weight: 650;
    letter-spacing: -0.01em;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .menu {
    position: relative;
    min-width: 0;
  }
  .menu summary {
    list-style: none;
    gap: var(--space-1);
    padding: 0 var(--space-2) 0 var(--space-3);
    margin-inline-end: calc(-1 * var(--space-2)); /* optical: the chevron sits on the content edge */
    max-width: 11rem;
    color: var(--text-muted);
  }
  .menu summary::-webkit-details-marker {
    display: none;
  }
  .menu[open] summary {
    background: var(--fill-1);
    color: var(--text);
  }
  .who {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .panel {
    position: absolute;
    right: calc(-1 * var(--space-2));
    top: calc(100% + var(--space-1));
    display: grid;
    gap: 2px;
    min-width: 12rem;
    padding: var(--space-1);
    background: var(--surface-3);
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-md);
    box-shadow: var(--shadow-2);
    transform-origin: top right;
    transition:
      opacity var(--dur-pop) var(--ease-out),
      scale var(--dur-pop) var(--ease-out);
  }
  @starting-style {
    .menu[open] .panel {
      opacity: 0;
    }
  }
  @media (prefers-reduced-motion: no-preference) {
    @starting-style {
      .menu[open] .panel {
        scale: 0.96;
      }
    }
  }
  .item {
    justify-content: flex-start;
    border-radius: calc(var(--radius-md) - var(--space-1)); /* concentric with the panel */
    --press-scale: 1;
  }
</style>
