<script lang="ts">
  import Header from './components/Header.svelte';
  import { router } from './lib/router.svelte';
  import { session } from './lib/session.svelte';
  import Login from './views/Login.svelte';
  import Name from './views/Name.svelte';
  import Videos from './views/Videos.svelte';
  import Processing from './views/Processing.svelte';

  const r = $derived(router.route);
  // Sign-in and the first-run name screen carry their own logomark: no header there.
  const bare = $derived(
    session.status === 'anon' || r.name === 'login' || (r.name === 'name' && !session.name),
  );

  // The editor is its own lazily loaded chunk (JS + CSS + caption font).
  let editorView: Promise<typeof import('./views/Editor.svelte')> | undefined;
  const loadEditor = () => (editorView ??= import('./views/Editor.svelte'));
  let exportView: Promise<typeof import('./views/Export.svelte')> | undefined;
  const loadExport = () => (exportView ??= import('./views/Export.svelte'));

  void session.load();
</script>

{#if !bare}<Header />{/if}

{#if session.status === 'unknown'}
  <main class="page page-narrow" aria-busy="true"><p class="muted">Loading…</p></main>
{:else if session.status === 'error'}
  <main class="page page-narrow">
    <h1>Can't reach the server</h1>
    <p class="muted">Check your connection, then try again.</p>
    <button class="btn btn-primary btn-block" type="button" onclick={() => session.load()}>Retry</button>
  </main>
{:else if r.name === 'login'}
  <Login />
{:else if r.name === 'name'}
  <Name />
{:else if r.name === 'processing'}
  <Processing id={r.id} />
{:else if r.name === 'editor'}
  {#await loadEditor()}
    <main class="page" aria-busy="true"><p class="muted">Loading editor…</p></main>
  {:then m}
    {#key r.id}<m.default id={r.id} />{/key}
  {:catch}
    <main class="page page-narrow">
      <h1>Couldn't load the editor</h1>
      <p class="muted">Check your connection, then reload the page.</p>
    </main>
  {/await}
{:else if r.name === 'export'}
  {#await loadExport()}
    <main class="page page-narrow" aria-busy="true"><p class="muted">Loading…</p></main>
  {:then m}
    <m.default id={r.id} rid={r.rid} />
  {:catch}
    <main class="page page-narrow">
      <h1>Couldn't load this page</h1>
      <p class="muted">Check your connection, then reload the page.</p>
    </main>
  {/await}
{:else}
  <Videos />
{/if}
