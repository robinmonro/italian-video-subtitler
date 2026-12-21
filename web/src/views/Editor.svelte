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
  import Icon from '../components/Icon.svelte';
  import ConflictDialog from '../components/ConflictDialog.svelte';
  import SaveStatus from '../components/SaveStatus.svelte';
  import ExportSheet from '../components/ExportSheet.svelte';
  import SpeakersSheet from '../components/SpeakersSheet.svelte';
  import Transport from '../components/Transport.svelte';
  import VideoPane from '../components/VideoPane.svelte';
  import ShortcutsDialog from '../components/ShortcutsDialog.svelte';
  import { SEEK_STEP, shortcutFor } from '../lib/shortcuts';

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
  let helpOpen = $state(false);
  /** Where focus goes back to when the shortcuts dialog closes. */
  let helpReturn: HTMLElement | null = null;
  /** Height of the sticky video block (portrait): focused items scroll clear of it. */
  let topH = $state(0);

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

  // WCAG 2.4.11: html's scroll-padding-top (app.css) keeps focus out from under the sticky
  // video in portrait; at ≥ 768 px the video is beside the list and only the header counts.
  $effect(() => {
    const s = document.documentElement.style;
    s.setProperty('--sticky-h', `${topH}px`);
    return () => s.removeProperty('--sticky-h');
  });

  // Desktop shortcuts (F14; lib/shortcuts.ts). Block actions (split, merge, set start/end)
  // are handled by the open BlockEditor.
  function onkeydown(e: KeyboardEvent) {
    if (status !== 'ready') return;
    switch (shortcutFor(e)) {
      case 'toggle':
        player.toggle();
        break;
      case 'back':
        player.seek(editor.currentTime - SEEK_STEP);
        break;
      case 'forward':
        player.seek(editor.currentTime + SEEK_STEP);
        break;
      case 'undo':
        editor.undo();
        break;
      case 'redo':
        editor.redo();
        break;
      case 'help':
        openHelp();
        break;
      default:
        return;
    }
    e.preventDefault();
  }
  function openHelp() {
    helpReturn = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    helpOpen = true;
  }

  const base = $derived(`/api/projects/${encodeURIComponent(id)}`);
</script>

<svelte:window {onkeydown} />

<main class="page" {onfocusout}>
  <h1 class="visually-hidden">Edit captions</h1>
  <div class="split">
    <section class="sticky top" aria-label="Video" bind:offsetHeight={topH}>
      <VideoPane
        {editor}
        {player}
        src={`${base}/proxy.mp4`}
        poster={`${base}/poster.jpg`}
        compact={selected !== null}
      />
      <Transport {player} />
      <SaveStatus {autosave} />
      <div class="toolbar">
        <button class="btn keys-btn" type="button" aria-haspopup="dialog" onclick={openHelp}>
          <Icon name="keyboard" /> Keyboard shortcuts
        </button>
        <HistoryButtons {editor} />
      </div>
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
          onclick={() => (exportOpen = true)}>Export<Icon name="chevron-right" size={18} /></button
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

{#if helpOpen}
  <ShortcutsDialog
    onclose={() => {
      helpOpen = false;
      if (helpReturn?.isConnected) helpReturn.focus();
      helpReturn = null;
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
  /* Desktop: the video column sticks beside the list and scrolls on its own if taller than
     the window (the list scrolls with the page). */
  @media (min-width: 768px) {
    .top {
      max-height: calc(100dvh - var(--header-h) - 2 * var(--space-4));
      overflow-y: auto;
      overscroll-behavior: contain;
      padding: 4px; /* room for focus outlines inside the scroller */
      margin: -4px;
    }
  }
  .toolbar {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: var(--space-2);
    padding-top: var(--space-1);
  }
  .keys-btn {
    display: none; /* phones and tablets in portrait: no hardware keyboard expected */
    margin-right: auto;
    padding: 0 var(--space-3);
    font-size: var(--text-sm);
  }
  @media (min-width: 768px) {
    .keys-btn {
      display: inline-flex;
    }
  }
  .actions {
    display: flex;
    justify-content: space-between;
    gap: var(--space-3);
  }
  .actions .btn-primary {
    gap: var(--space-1);
    padding-right: var(--space-3); /* trailing chevron: optically even padding */
  }
</style>
