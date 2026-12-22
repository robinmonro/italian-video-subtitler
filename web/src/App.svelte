<script lang="ts">
  import type { Component } from 'svelte';
  import Header from './components/Header.svelte';
  import { router, type Route } from './lib/router.svelte';
  import { session } from './lib/session.svelte';
  import Videos from './views/Videos.svelte';

  const r = $derived(router.route);
  // Sign-in and the first-run name screen carry their own logomark: no header there.
  const bare = $derived(
    session.status === 'anon' || r.name === 'login' || (r.name === 'name' && !session.name),
  );

  // Lazily loaded views, each its own chunk (the editor also brings its CSS and caption font).
  // Keeps the first load small; the router waits for them during a view transition.
  const LOADERS = {
    login: () => import('./views/Login.svelte'), // rare: sessions last; signed-out first visits wait one round trip
    name: () => import('./views/Name.svelte'), // first run, and Change name
    processing: () => import('./views/Processing.svelte'),
    editor: () => import('./views/Editor.svelte'),
    export: () => import('./views/Export.svelte'),
  };
  type Lazy = keyof typeof LOADERS;
  const isLazy = (name: string): name is Lazy => name in LOADERS;

  /** Loaded views; `false` after a failed load (the next visit tries again). */
  let views = $state.raw<Partial<Record<Lazy, Component<any> | false>>>({});
  const loading = new Map<Lazy, Promise<void>>();

  function load(name: Lazy): Promise<void> {
    let p = loading.get(name);
    if (!p) {
      const done = (v?: Component<any> | false) => void (views = { ...views, [name]: v });
      done(); // a retry shows "Loading…" again, not the last error
      p = LOADERS[name]().then(
        (m) => done(m.default),
        () => {
          loading.delete(name);
          done(false);
        },
      );
      loading.set(name, p);
    }
    return p;
  }

  router.setPrepare((route: Route) => (isLazy(route.name) ? load(route.name) : undefined));

  // Prefetch the likely next view once the current one has settled, so moving on never waits
  // for a chunk: Processing from My videos (an upload or a processing card leads there), the
  // editor from Processing, and the name screen that can follow sign-in.
  const NEXT: Partial<Record<Route['name'], Lazy>> = { login: 'name', videos: 'processing', processing: 'editor' };
  $effect(() => {
    const next = session.status !== 'unknown' && NEXT[r.name];
    if (!next) return;
    const t = setTimeout(() => load(next), 1500);
    return () => clearTimeout(t);
  });

  const lazy = $derived(isLazy(r.name) ? r.name : null);
  const View = $derived(lazy && views[lazy]);
  const id = $derived('id' in r ? r.id : undefined);

  void session.load();
</script>

{#if !bare}<Header />{/if}

{#if session.status === 'unknown'}
  <main class="page page-narrow" aria-busy="true"><p class="muted">Loading…</p></main>
{:else if session.status === 'error'}
  <main class="page page-narrow">
    <h1>Can’t reach the server</h1>
    <p class="muted">Check your connection, then try again.</p>
    <button class="btn btn-primary btn-block" type="button" onclick={() => session.load()}>Retry</button>
  </main>
{:else if lazy}
  {#if View}
    <!-- Another clip in the editor gets a fresh editor; a new render keeps the export view. -->
    {#key id}<View {id} rid={r.name === 'export' ? r.rid : undefined} />{/key}
  {:else if View === false}
    <main class="page page-narrow">
      <h1>Couldn’t load this page</h1>
      <p class="muted">Check your connection, then reload the page.</p>
    </main>
  {:else}
    <main class="page page-narrow" aria-busy="true"><p class="muted">Loading…</p></main>
  {/if}
{:else}
  <Videos />
{/if}

<style>
  /* Route transitions (P5.1; router.svelte.ts starts them and sets html[data-nav]).
     A ~200 ms cross-fade with a slight slide: forward (My videos → Processing → Editor →
     Export) moves left, back moves right. The sticky header is captured on its own so it stays
     put while the page under it moves. Reduced motion: the router doesn't start one at all. */
  :global(html[data-nav] header.bar) {
    view-transition-name: app-header;
  }
  :global(::view-transition-group(root)),
  :global(::view-transition-group(app-header)) {
    animation-duration: var(--dur);
    animation-timing-function: var(--ease-out);
  }
  :global(::view-transition-old(root)) {
    animation: var(--dur) var(--ease-out) both route-out;
  }
  :global(::view-transition-new(root)) {
    animation: var(--dur) var(--ease-out) both route-in;
  }
  :global(::view-transition-old(app-header)),
  :global(::view-transition-new(app-header)) {
    animation-duration: var(--dur);
  }
  :global(html[data-nav='back']::view-transition-old(root)),
  :global(html[data-nav='back']::view-transition-new(root)) {
    --vt-dir: -1;
  }
  @keyframes -global-route-out {
    to {
      opacity: 0;
      translate: calc(var(--space-5) * var(--vt-dir, 1) * -1 * var(--motion)) 0;
    }
  }
  @keyframes -global-route-in {
    from {
      opacity: 0;
      translate: calc(var(--space-5) * var(--vt-dir, 1) * var(--motion)) 0;
    }
  }
</style>
