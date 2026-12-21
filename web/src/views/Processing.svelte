<script lang="ts">
  // Polls GET /api/projects/{id} every 2 s (If-None-Match; paused while the tab is hidden)
  // and opens the editor once the project is ready.
  import { ApiError, api, getConditional } from '../lib/api';
  import { router } from '../lib/router.svelte';
  import Icon from '../components/Icon.svelte';
  import { RETRY_STATUS, errorCode, titleOf, type Project, type ProjectStatus, type RetryResult } from '../lib/projects';

  let { id }: { id: string } = $props();

  const POLL_MS = 2000;
  const STAGES = ['Uploading', 'Preparing', 'Transcribing', 'Translating'] as const;
  const STAGE_OF: Record<ProjectStatus, number> = {
    uploading: 0,
    queued: 1,
    ingesting: 1,
    transcribing: 2,
    translating: 3,
    ready: 4,
    failed: -1,
  };

  let project = $state<Project | null>(null);
  let missing = $state(false);
  let offline = $state(false);
  let retrying = $state(false);
  // Where a failure stopped: the failed job's kind, else the last stage seen.
  const STAGE_OF_JOB: Record<string, number> = { ingest: 1, transcribe: 2, translate: 3 };
  let lastStage = $state(1);

  const status = $derived(project?.status);
  const stage = $derived(status ? (status === 'failed' ? (STAGE_OF_JOB[project?.job?.kind ?? ''] ?? lastStage) : STAGE_OF[status]) : 1);
  const progress = $derived.by(() => {
    const p = project?.job?.progress ?? 0;
    const v = p > 1 ? p : p * 100;
    return Math.max(0, Math.min(100, Math.round(v)));
  });

  let restart = () => {};

  $effect(() => {
    const pid = id;
    let etag: string | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let ctrl: AbortController | null = null;
    let stopped = false;

    const schedule = () => {
      clearTimeout(timer);
      if (!stopped && !document.hidden) timer = setTimeout(poll, POLL_MS);
    };

    async function poll() {
      clearTimeout(timer);
      ctrl?.abort();
      ctrl = new AbortController();
      try {
        const r = await getConditional<Project>(`/projects/${pid}`, etag, ctrl.signal);
        offline = false;
        etag = r.etag;
        if (r.data) {
          project = r.data;
          if (r.data.status !== 'failed') lastStage = STAGE_OF[r.data.status];
          if (r.data.status === 'ready') {
            stopped = true;
            router.go(`/v/${pid}`, true);
            return;
          }
          if (r.data.status === 'failed') return; // stop polling until Retry
        }
      } catch (e) {
        if (e instanceof DOMException && e.name === 'AbortError') return;
        if (e instanceof ApiError && e.status === 404) {
          missing = true;
          return;
        }
        if (e instanceof ApiError && e.status === 401) return;
        offline = true;
      }
      schedule();
    }

    const onVis = () => {
      if (document.hidden) {
        clearTimeout(timer);
        ctrl?.abort();
      } else if (!stopped && project?.status !== 'failed' && !missing) void poll();
    };
    document.addEventListener('visibilitychange', onVis);
    void poll();
    restart = () => void poll();

    return () => {
      stopped = true;
      clearTimeout(timer);
      ctrl?.abort();
      document.removeEventListener('visibilitychange', onVis);
    };
  });

  async function retry() {
    retrying = true;
    try {
      const r = await api.post<RetryResult>(`/projects/${id}/retry`);
      if (project) {
        project = { ...project, status: RETRY_STATUS[r.stage] ?? 'queued', error: null, retryable: false, job: null };
      }
      restart();
    } catch (e) {
      if (project) project = { ...project, error: `Retry failed (${errorCode(e)}). Try again later.` };
    } finally {
      retrying = false;
    }
  }
</script>

<main class="page page-narrow">
  {#if missing}
    <h1>Video not found</h1>
    <p class="muted">It may have been deleted or expired.</p>
    <a class="btn btn-block" href="#/videos">Back to videos</a>
  {:else}
    <h1>{status === 'failed' ? "Couldn't process this video" : 'Processing'}</h1>
    {#if project}<p class="muted name">{titleOf(project)}</p>{/if}

    <ol class="stages" aria-label="Progress">
      {#each STAGES as label, i (label)}
        {const state = $derived(i < stage ? 'done' : i === stage ? (status === 'failed' ? 'failed' : 'current') : 'todo')}
        <li class={state} aria-current={state === 'current' ? 'step' : undefined} data-state={state}>
          <span class="dot" aria-hidden="true"
            >{#if state === 'done'}<Icon name="check" size={18} />{:else if state === 'failed'}<Icon name="alert" size={18} />{/if}</span
          >
          <span class="label">
            {label}
            {#if state === 'current' && status && status !== 'uploading' && progress > 0}
              <span class="muted"> · {progress}%</span>
            {/if}
            <span class="visually-hidden">
              {state === 'done' ? '(done)' : state === 'current' ? '(in progress)' : state === 'failed' ? '(failed)' : ''}
            </span>
          </span>
        </li>
      {/each}
    </ol>

    {#if status === 'failed'}
      <p class="error" role="alert">{project?.error || project?.job?.error || 'Something went wrong while processing this video.'}</p>
      <div class="actions">
        {#if project?.retryable}
          <button class="btn btn-primary btn-block" type="button" onclick={retry} disabled={retrying}>Retry</button>
        {/if}
        <a class="btn btn-block" href="#/videos">Back to videos</a>
      </div>
    {:else if status === 'uploading'}
      <p class="muted">The upload didn't finish. Go back and pick the same file to resume it.</p>
      <a class="btn btn-block" href="#/videos">Back to videos</a>
    {:else}
      <p class="muted" aria-live="polite">
        {offline ? 'Connection lost — retrying…' : 'Usually 1–2 minutes. The editor opens automatically when ready.'}
      </p>
      <a class="btn btn-block" href="#/videos">Back to videos</a>
    {/if}
  {/if}
</main>

<style>
  .name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .stages {
    list-style: none;
    padding: 0;
    margin: var(--space-5) 0;
    display: grid;
    gap: var(--space-3);
  }
  .stages li {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-height: var(--target);
    color: var(--text-muted);
  }
  .stages li.done,
  .stages li.current,
  .stages li.failed {
    color: var(--text);
  }
  .stages li.current {
    font-weight: 600;
  }
  .dot {
    flex: none;
    display: inline-grid;
    place-items: center;
    width: 28px;
    height: 28px;
    border-radius: 50%;
    border: 2px solid var(--border);
  }
  .dot :global(.icon) {
    stroke-width: 2.5;
  }
  .done .dot {
    background: var(--ok);
    border-color: var(--ok);
    color: var(--on-status);
  }
  .failed .dot {
    background: var(--danger);
    border-color: var(--danger);
    color: var(--on-status);
  }
  .current .dot {
    border-color: var(--accent);
    border-top-color: transparent;
    animation: spin 0.9s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .current .dot {
      animation: none;
      border-top-color: var(--accent);
      background: var(--surface-2);
    }
  }
  .error {
    padding: var(--space-3);
    border-radius: var(--radius-md);
    background: var(--surface);
    border-left: 4px solid var(--danger);
  }
  .actions {
    display: grid;
    gap: var(--space-2);
  }
</style>
