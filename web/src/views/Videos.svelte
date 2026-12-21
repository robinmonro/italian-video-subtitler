<script lang="ts">
    import Icon from '../components/Icon.svelte';
  import Uploader from '../components/Uploader.svelte';
  import { api } from '../lib/api';
  import {
    STATUS_LABEL,
    expiresIn,
    formatDuration,
    statusTone,
    titleOf,
    type ProjectSummary,
  } from '../lib/projects';

  let list = $state<ProjectSummary[] | null>(null);
  let loadError = $state(false);
  let confirming = $state<string | null>(null);
  let deleting = $state<string | null>(null);
  let now = $state(Date.now() / 1000);
  let uploader = $state<ReturnType<typeof Uploader>>();

  const empty = $derived(list?.length === 0);

  async function load() {
    try {
      const r = await api.get<{ projects: ProjectSummary[] }>('/projects');
      list = r.projects;
      loadError = false;
      now = Date.now() / 1000;
    } catch {
      loadError = list === null;
    }
  }

  $effect(() => {
    void load();
    const onVis = () => {
      if (!document.hidden) void load();
    };
    document.addEventListener('visibilitychange', onVis);
    // Refresh while something is still processing, so statuses move on their own.
    const t = setInterval(() => {
      if (!document.hidden && list?.some((p) => statusTone(p.status) === 'busy')) void load();
    }, 10_000);
    return () => {
      document.removeEventListener('visibilitychange', onVis);
      clearInterval(t);
    };
  });

  const href = (p: ProjectSummary) => (p.status === 'ready' ? `#/v/${p.id}` : `#/v/${p.id}/processing`);

  function closeMenu(e: Event) {
    (e.currentTarget as HTMLElement).closest('details')?.removeAttribute('open');
  }

  async function remove(id: string) {
    deleting = id;
    try {
      await api.del(`/projects/${id}`);
      list = list?.filter((p) => p.id !== id) ?? null;
    } catch {
      await load();
    } finally {
      deleting = null;
      confirming = null;
    }
  }

  // The whole page takes a dropped video file (desktop). A depth counter, because dragenter and
  // dragleave fire for every child element the pointer crosses.
  let dragDepth = 0;
  let dragging = $state(false);
  const hasFiles = (e: DragEvent) => !!e.dataTransfer?.types.includes('Files');

  function onDragEnter(e: DragEvent) {
    if (!hasFiles(e)) return;
    e.preventDefault();
    dragDepth++;
    dragging = true;
  }
  function onDragOver(e: DragEvent) {
    if (!hasFiles(e)) return;
    e.preventDefault(); // allow the drop (else the browser opens the file)
    if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
  }
  function onDragLeave(e: DragEvent) {
    if (!hasFiles(e)) return;
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) dragging = false;
  }
  function onDrop(e: DragEvent) {
    if (!hasFiles(e)) return;
    e.preventDefault();
    dragDepth = 0;
    dragging = false;
    const file = e.dataTransfer?.files[0];
    if (file) void uploader?.start(file);
  }
</script>

<svelte:window ondragenter={onDragEnter} ondragover={onDragOver} ondragleave={onDragLeave} ondrop={onDrop} />

<main class="page">
  <div class={['top', { 'is-empty': empty }]}>
    <h1>My videos</h1>
    {#if empty}
      <div class="empty" data-testid="empty">
        <div class="phone" aria-hidden="true">
          <svg class="scene" viewBox="0 0 90 160" preserveAspectRatio="xMidYMax slice">
            <circle cx="45" cy="64" r="17" />
            <path d="M8 160c0-38 16-56 37-56s37 18 37 56z" />
          </svg>
          <span class="caption"><span>Ciao a tutti!</span><span>Hi everyone!</span></span>
        </div>
        <h2>No videos yet</h2>
        <p class="lede">
          Upload a short video. We’ll transcribe it, translate it, and you can fix the captions before you
          export.
        </p>
      </div>
    {/if}
    <Uploader bind:this={uploader} inline={!empty} onchange={load} />
  </div>

  {#if list === null}
    {#if loadError}
      <p class="state" role="alert">
        Couldn’t load your videos. <button class="btn" type="button" onclick={load}>Retry</button>
      </p>
    {:else}
      <p class="muted state" aria-busy="true">Loading…</p>
    {/if}
  {:else if list.length > 0}
    <ul class="cards" aria-label="Your videos">
      {#each list as p (p.id)}
        {const title = $derived(titleOf(p))}
        {const tone = $derived(statusTone(p.status))}
        <li class="card" data-testid="video-card">
          <a class="main" href={href(p)}>
            <span class="frame">
              {#if p.thumbnail}
                <img src={p.thumbnail} alt="" loading="lazy" />
              {:else}
                <Icon name="play" size={18} />
              {/if}
            </span>
            <span class="info">
              <strong class="title">{title}</strong>
              <span
                class={[
                  'chip',
                  { 'chip-ok': tone === 'ok', 'chip-danger': tone === 'bad', 'chip-accent': tone === 'busy' },
                ]}
              >
                {#if tone === 'ok'}<Icon name="check" size={14} />{:else if tone === 'bad'}<Icon
                    name="alert"
                    size={14}
                  />{:else if tone === 'busy'}<span class="spinner" aria-hidden="true"></span>{/if}
                {STATUS_LABEL[p.status]}
              </span>
              <span class="meta tnum">
                {#if p.duration}{formatDuration(p.duration)}<span class="sep" aria-hidden="true">·</span>{/if}{expiresIn(
                  p.expires_at,
                  now,
                )}
              </span>
            </span>
          </a>
          <details class="more">
            <summary class="btn btn-ghost btn-icon" aria-label="More actions for {title}"><Icon name="more" /></summary>
            <div class="panel">
              <button
                class="btn btn-ghost btn-block item"
                type="button"
                onclick={(e) => {
                  closeMenu(e);
                  confirming = p.id;
                }}>Delete…</button
              >
            </div>
          </details>
          {#if confirming === p.id}
            <div class="confirm" role="group" aria-label="Confirm delete">
              <span>Delete this video? This can’t be undone.</span>
              <button class="btn" type="button" onclick={() => (confirming = null)}>Keep</button>
              <button class="btn btn-danger" type="button" disabled={deleting === p.id} onclick={() => remove(p.id)}>
                Delete
              </button>
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}

  {#if dragging}
    <div class="drop">
      <span class="drop-label"><Icon name="upload" size={22} />Drop to upload</span>
    </div>
  {/if}
</main>

<style>
  /* The caption face, for the empty-state sample (same file as CaptionOverlay; loads only when
     the empty state shows). */
  @font-face {
    font-family: 'Poppins Caption';
    font-weight: 700;
    font-style: normal;
    font-display: block;
    src: url('/fonts/Poppins-Bold-latin.woff2') format('woff2');
  }

  .top {
    display: grid;
    gap: var(--space-3);
  }
  .top h1 {
    margin: 0;
  }

  /* Empty state: a phone showing what the app makes, one sentence, the Upload button. */
  .empty {
    display: grid;
    justify-items: center;
    text-align: center;
    margin-top: var(--space-4);
  }
  .phone {
    position: relative;
    width: 8.5rem;
    aspect-ratio: 9 / 16;
    margin-bottom: var(--space-5);
    border-radius: 1.25rem;
    background: var(--stage);
    /* Bezel: a hairline ring just outside the screen. No shadow (one elevation language). */
    box-shadow:
      0 0 0 3px var(--bg),
      0 0 0 4px var(--border);
    overflow: hidden;
  }
  .scene {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    fill: color-mix(in oklch, var(--on-stage) 9%, transparent);
  }
  /* Like the burn: white Poppins Bold, speaker-1 outline, soft drop shadow. */
  .caption {
    position: absolute;
    inset: auto 0 18% 0;
    display: grid;
    gap: 0.2em;
    font: 700 0.8rem / 1.1 'Poppins Caption', sans-serif;
    font-synthesis: none;
    color: var(--on-stage);
    -webkit-text-stroke: 0.16em var(--spk-1);
    paint-order: stroke fill;
    text-shadow: 0 0.05em 0.15em var(--stage);
    white-space: nowrap;
  }
  .caption span:last-child {
    font-size: 0.95em;
  }
  .empty h2 {
    margin: 0 0 var(--space-2);
  }
  .lede {
    max-width: 21rem;
    margin: 0 0 var(--space-4);
    color: var(--text-muted);
  }

  .state {
    margin-top: var(--space-5);
  }

  /* Cards: one elevation (a --surface fill; no border, no shadow). */
  .cards {
    list-style: none;
    padding: 0;
    margin: var(--space-5) 0 0;
    display: grid;
    gap: var(--space-2);
  }
  .card {
    position: relative;
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    border-radius: var(--radius-lg);
    background: var(--surface);
    transition: background-color var(--dur-fast) var(--ease);
  }
  .card:has(.main:active) {
    background: var(--surface-2);
  }
  .main {
    display: grid;
    grid-template-columns: 4.5rem minmax(0, 1fr);
    gap: var(--space-3);
    align-items: center;
    padding: var(--space-2);
    color: inherit;
    text-decoration: none;
    border-radius: var(--radius-lg);
    min-width: 0;
  }
  /* The thumbnail at its real aspect, on the dark stage, in a fixed-height frame. */
  .frame {
    display: grid;
    place-items: center;
    height: 6rem;
    border-radius: calc(var(--radius-lg) - var(--space-2));
    background: var(--stage);
    color: color-mix(in oklch, var(--on-stage) 45%, transparent);
    overflow: hidden;
  }
  .frame img {
    width: 100%;
    height: 100%;
    object-fit: contain;
  }
  .info {
    display: grid;
    gap: var(--space-1);
    justify-items: start;
    min-width: 0;
    padding-block: var(--space-1);
  }
  .title {
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-weight: 600;
  }
  .info .chip {
    margin-block: 2px;
  }
  .meta {
    font-size: var(--text-sm);
    color: var(--text-muted);
  }
  .sep {
    margin-inline: 0.4em;
  }
  .spinner {
    width: 0.7rem;
    height: 0.7rem;
    border-radius: 50%;
    border: 1.5px solid currentColor;
    border-top-color: transparent;
  }
  @media (prefers-reduced-motion: no-preference) {
    .spinner {
      animation: spin 0.9s linear infinite;
    }
  }
  @keyframes spin {
    to {
      rotate: 1turn;
    }
  }

  .more {
    position: relative;
    padding: var(--space-1);
  }
  .more summary {
    list-style: none;
    color: var(--text-muted);
  }
  .more summary::-webkit-details-marker {
    display: none;
  }
  .more[open] summary {
    background: var(--fill-1);
    color: var(--text);
  }
  .panel {
    position: absolute;
    right: var(--space-1);
    top: calc(100% - var(--space-1));
    z-index: 5;
    min-width: 11rem;
    padding: var(--space-1);
    background: var(--surface-3);
    border-radius: var(--radius-md);
    box-shadow: var(--shadow-2);
  }
  .item {
    justify-content: flex-start;
    color: var(--danger);
    border-radius: calc(var(--radius-md) - var(--space-1));
  }
  .confirm {
    grid-column: 1 / -1;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: flex-end;
    gap: var(--space-2);
    padding: var(--space-1) var(--space-3) var(--space-3);
  }
  .confirm span {
    flex: 1 1 12rem;
  }

  /* Drop target overlay (drag a video file onto the page). */
  .drop {
    position: fixed;
    inset: var(--space-3);
    z-index: 50;
    display: grid;
    place-items: center;
    border: 2px dashed var(--accent);
    border-radius: var(--radius-lg);
    background: color-mix(in oklch, var(--accent-soft) 88%, transparent);
    pointer-events: none;
    animation: drop-in var(--dur-fast) var(--ease-out);
  }
  @keyframes drop-in {
    from {
      opacity: 0;
    }
  }
  .drop-label {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    padding: var(--space-3) var(--space-5);
    border-radius: var(--radius-pill);
    background: var(--surface-3);
    box-shadow: var(--shadow-2);
    color: var(--accent);
    font-weight: 600;
    font-size: var(--text-lg);
  }

  @media (hover: hover) and (pointer: fine) {
    .card:has(.main:hover) {
      background: var(--surface-2);
    }
  }

  @media (min-width: 768px) {
    .top:not(.is-empty) {
      grid-template-columns: minmax(0, 1fr) auto;
      grid-template-areas:
        'title upload'
        'note note'
        'below below';
      column-gap: var(--space-4);
      row-gap: var(--space-1);
    }
    .top:not(.is-empty) h1 {
      grid-area: title;
      align-self: center;
    }
    .empty {
      margin-top: var(--space-6);
    }
    .phone {
      width: 9.5rem;
    }
    .caption {
      font-size: 0.9rem;
    }

    .cards {
      grid-template-columns: repeat(auto-fill, minmax(18rem, 1fr));
      gap: var(--space-4);
    }
    .card {
      display: block;
    }
    .main {
      grid-template-columns: minmax(0, 1fr);
      gap: var(--space-3);
      padding: 0 0 var(--space-3);
    }
    .frame {
      height: 11rem;
      border-radius: var(--radius-lg) var(--radius-lg) 0 0;
    }
    .info {
      padding: 0 calc(var(--target) + var(--space-3)) 0 var(--space-4);
    }
    .more {
      position: absolute;
      top: calc(11rem + var(--space-1));
      right: var(--space-2);
    }
  }
</style>
