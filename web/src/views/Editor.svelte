<script lang="ts">
  // Editor shell (#/v/:id): loads the caption doc, then video + transport (sticky) and the
  // caption list. Lazily loaded by App.svelte (own chunk).
  import { untrack } from 'svelte';
  import { api, ApiError } from '../lib/api';
  import { Autosave } from '../lib/autosave.svelte';
  import { Editor, type CaptionDoc } from '../lib/editor.svelte';
  import { Player } from '../lib/player.svelte';
  import CaptionList from '../components/CaptionList.svelte';
  import HistoryButtons from '../components/HistoryButtons.svelte';
  import ConflictDialog from '../components/ConflictDialog.svelte';
  import SaveStatus from '../components/SaveStatus.svelte';
  import ExportSheet from '../components/ExportSheet.svelte';
  import SpeakersSheet from '../components/SpeakersSheet.svelte';
  import Transport from '../components/Transport.svelte';
  import VideoPane from '../components/VideoPane.svelte';

  let { id }: { id: string } = $props();

  const editor = new Editor();
  const player = new Player(editor);
  const autosave = new Autosave(editor, untrack(() => id)); // App.svelte keys this view by id
  let status: 'loading' | 'ready' | 'error' = $state('loading');
  let error = $state('');
  let selected: string | null = $state(null);
  let exportOpen = $state(false);
  let exportBtn: HTMLButtonElement | undefined = $state();
  let speakersOpen = $state(false);
  let speakersBtn: HTMLButtonElement | undefined = $state();

  async function load() {
    status = 'loading';
    try {
      const doc = await api.get<CaptionDoc>(`/projects/${encodeURIComponent(id)}/captions`);
      editor.load(doc);
      autosave.restore(doc); // a newer copy saved on this phone wins (or asks)
      status = 'ready';
    } catch (e) {
      error = e instanceof ApiError ? e.message : 'Could not load the captions.';
      status = 'error';
    }
  }
  void load();

  // Autosave (F11): debounce after each edit; save at once when a field loses focus.
  $effect(() => {
    void editor.revision;
    untrack(() => autosave.changed());
  });
  $effect(() => autosave.attach());
  function onfocusout(e: FocusEvent) {
    const t = e.target as HTMLElement | null;
    if (t?.matches('textarea, input')) void autosave.flush();
  }

  const base = $derived(`/api/projects/${encodeURIComponent(id)}`);
</script>

<main class="page" {onfocusout}>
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
      <SaveStatus {autosave} />
      <HistoryButtons {editor} />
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
        <CaptionList {editor} {player} projectId={id} bind:selected beforeRetranslate={() => autosave.flush()} />
      {/if}
      <div class="actions">
        <button
          class="btn"
          type="button"
          aria-haspopup="dialog"
          bind:this={speakersBtn}
          disabled={status !== 'ready'}
          onclick={() => (speakersOpen = true)}>Speakers</button
        >
        <button
          class="btn btn-primary"
          type="button"
          bind:this={exportBtn}
          disabled={status !== 'ready'}
          onclick={() => (exportOpen = true)}>Export ▸</button
        >
      </div>
    </section>
  </div>
</main>

<ConflictDialog {autosave} />

{#if speakersOpen}
  <SpeakersSheet
    {editor}
    onclose={() => {
      speakersOpen = false;
      speakersBtn?.focus();
    }}
  />
{/if}

{#if exportOpen}
  <ExportSheet
    {id}
    {editor}
    flush={async () => {
      await autosave.flush();
      return !autosave.pending;
    }}
    onclose={() => {
      exportOpen = false;
      exportBtn?.focus();
    }}
  />
{/if}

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
