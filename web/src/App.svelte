<script lang="ts">
  import Header from './components/Header.svelte';
  import { router } from './lib/router.svelte';
  import { session } from './lib/session.svelte';
  import Login from './views/Login.svelte';
  import Name from './views/Name.svelte';
  import Videos from './views/Videos.svelte';
  import Processing from './views/Processing.svelte';
  import Editor from './views/Editor.svelte';
  import Export from './views/Export.svelte';

  const r = $derived(router.route);

  void session.load();
</script>

<Header />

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
  {#key r.id}<Editor id={r.id} />{/key}
{:else if r.name === 'export'}
  <Export id={r.id} rid={r.rid} />
{:else}
  <Videos />
{/if}
