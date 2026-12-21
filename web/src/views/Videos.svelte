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
</script>

<main class="page">
  <h1>My videos</h1>
  <Uploader onchange={load} />

  {#if list === null}
    {#if loadError}
      <p class="muted state" role="alert">Couldn't load your videos. <button class="btn" type="button" onclick={load}>Retry</button></p>
    {:else}
      <p class="muted state" aria-busy="true">Loading…</p>
    {/if}
  {:else if list.length === 0}
    <div class="empty" data-testid="empty">
      <p><strong>No videos yet.</strong></p>
      <p class="muted">Upload a short Italian video to get IT&nbsp;+&nbsp;EN captions you can edit and export.</p>
    </div>
  {:else}
    <ul class="cards" aria-label="Your videos">
      {#each list as p (p.id)}
        {const title = $derived(titleOf(p))}
        <li class="card" data-testid="video-card">
          <a class="main" href={href(p)}>
            {#if p.thumbnail}
              <img class="thumb" src={p.thumbnail} alt="" loading="lazy" />
            {:else}
              <span class="thumb" aria-hidden="true"></span>
            {/if}
            <span class="info">
              <strong class="title">{title}</strong>
              <span class="pill {statusTone(p.status)}">{STATUS_LABEL[p.status]}</span>
              <span class="muted meta">
                {#if p.duration}{formatDuration(p.duration)}{' · '}{/if}{expiresIn(p.expires_at, now)}
              </span>
            </span>
          </a>
          <details class="more">
            <summary class="btn" aria-label="More actions for {title}"><Icon name="more" /></summary>
            <div class="panel">
              <button
                class="btn btn-block danger"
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
              <span>Delete this video? This can't be undone.</span>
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
</main>

<style>
  .state {
    margin-top: var(--space-5);
  }
  .empty {
    margin-top: var(--space-5);
    padding: var(--space-5);
    text-align: center;
    border: 2px dashed var(--border);
    border-radius: var(--radius-lg);
  }
  .empty p:last-child {
    margin: 0;
  }
  .cards {
    list-style: none;
    padding: 0;
    margin: var(--space-5) 0 0;
    display: grid;
    gap: var(--space-3);
  }
  .card {
    position: relative;
    display: grid;
    grid-template-columns: 1fr auto;
    align-items: start;
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface);
  }
  .main {
    display: grid;
    grid-template-columns: 64px 1fr;
    gap: var(--space-3);
    align-items: center;
    padding: var(--space-3);
    color: inherit;
    text-decoration: none;
    border-radius: var(--radius-lg);
    min-width: 0;
  }
  .thumb {
    display: block;
    width: 64px;
    aspect-ratio: 9 / 16;
    object-fit: cover;
    border-radius: var(--radius-sm);
    background: linear-gradient(160deg, var(--surface-2), var(--border));
  }
  .info {
    display: grid;
    gap: var(--space-1);
    justify-items: start;
    min-width: 0;
  }
  .title {
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .meta {
    font-size: var(--text-sm);
  }
  .pill {
    font-size: var(--text-sm);
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    border: 1px solid currentColor;
  }
  .pill.ok {
    color: var(--ok);
  }
  .pill.busy {
    color: var(--accent);
  }
  .pill.bad {
    color: var(--danger);
  }
  .pill.idle {
    color: var(--text-muted);
  }
  .more {
    position: relative;
    padding: var(--space-2);
  }
  .more summary {
    list-style: none;
    border: none;
    background: transparent;
    font-size: var(--text-lg);
    padding: 0;
  }
  .more summary::-webkit-details-marker {
    display: none;
  }
  .panel {
    position: absolute;
    right: var(--space-2);
    z-index: 5;
    min-width: 10rem;
    padding: var(--space-2);
    background: var(--surface-3);
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-md);
    box-shadow: var(--shadow-2);
  }
  .danger {
    color: var(--danger);
  }
  .confirm {
    grid-column: 1 / -1;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: flex-end;
    gap: var(--space-2);
    padding: 0 var(--space-3) var(--space-3);
  }
  .confirm span {
    flex: 1 1 12rem;
  }
  .btn-danger {
    background: var(--danger);
    border-color: var(--danger);
    color: var(--on-status);
    font-weight: 600;
  }
  @media (min-width: 768px) {
    .cards {
      grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
    }
  }
</style>
