<script lang="ts">
  // Editor shell (#/v/:id): loads the caption doc, then video + transport (sticky) and the
  // caption list. Lazily loaded by App.svelte (own chunk).
  import { api, ApiError } from '../lib/api';
  import { Editor, type CaptionDoc } from '../lib/editor.svelte';
  import { Player } from '../lib/player.svelte';
  import CaptionList from '../components/CaptionList.svelte';
  import Transport from '../components/Transport.svelte';
  import VideoPane from '../components/VideoPane.svelte';

  let { id }: { id: string } = $props();

  const editor = new Editor();
  const player = new Player(editor);
  let status: 'loading' | 'ready' | 'error' = $state('loading');
  let error = $state('');
  let selected: string | null = $state(null);

  async function load() {
    status = 'loading';
    try {
      editor.load(await api.get<CaptionDoc>(`/projects/${encodeURIComponent(id)}/captions`));
      status = 'ready';
    } catch (e) {
      error = e instanceof ApiError ? e.message : 'Could not load the captions.';
      status = 'error';
    }
  }
  void load();

  const base = $derived(`/api/projects/${encodeURIComponent(id)}`);
</script>

<main class="page">
  <h1 class="visually-hidden">Edit captions</h1>
  <div class="split">
    <section class="sticky top" aria-label="Video">
      <VideoPane
        {editor}
        {player}
        src={`${base}/proxy.mp4`}
        poster={`${base}/poster.jpg`}
        compact={selected !== null}
      />
      <Transport {player} />
    </section>
    <section aria-label="Captions">
      {#if status === 'loading'}
        <p class="muted" aria-busy="true">Loading captions…</p>
      {:else if status === 'error'}
        <div role="alert">
          <p>{error}</p>
          <button class="btn" type="button" onclick={load}>Retry</button>
        </div>
      {:else}
        <CaptionList {editor} {player} bind:selected />
      {/if}
      <div class="actions">
        <button class="btn" type="button" disabled>Speakers</button>
        <a class="btn btn-primary" href="#/v/{id}/export/new">Export ▸</a>
      </div>
    </section>
  </div>
</main>

<style>
  /* Portrait: video + transport stick under the header; the list scrolls beneath. */
  @media (max-width: 767.98px) {
    .top {
      position: sticky;
      top: var(--header-h);
      z-index: 5;
      background: var(--bg);
    }
  }
  .actions {
    display: flex;
    justify-content: space-between;
    gap: var(--space-3);
  }
</style>
