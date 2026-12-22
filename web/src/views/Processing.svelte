<script lang="ts">
  // Polls GET /api/projects/{id} every 2 s (If-None-Match; paused while the tab is hidden)
  // and opens the editor once the project is ready.
  import { ApiError, api, getConditional } from '../lib/api';
  import { docTitle, router } from '../lib/router.svelte';
  import Icon from '../components/Icon.svelte';
  import { RETRY_STATUS, titleOf, type Project, type ProjectStatus, type RetryResult } from '../lib/projects';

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

  // Overall progress across the four stages (Uploading is done by the time this view shows).
  const overall = $derived(status === 'failed' ? 0 : Math.min(100, ((stage + (stage < 4 ? progress / 100 : 0)) / 4) * 100));

  // Stages completed before this view opened don't animate their check; later ones draw it once.
  let firstStage = $state<number | null>(null);
  $effect(() => {
    if (project && firstStage === null) firstStage = stage;
  });

  // The poster exists once ingest has read the video (the detail has w/h from then on).
  let posterFailed = $state(false);
  const poster = $derived(
    !posterFailed && project?.w ? `/api/projects/${id}/poster.jpg` : null,
  );

  // "Processing clip.mp4 · Italian Subtitler" once the name is known (the router set "Processing").
  const name = $derived(project ? titleOf(project) : null);
  $effect(() => {
    if (name) document.title = docTitle(status === 'failed' ? `Couldn’t process ${name}` : `Processing ${name}`);
  });

  // Honest ETA: the usual time, and a plain note once it runs long.
  const startedAt = Date.now();
  let now = $state(Date.now());
  $effect(() => {
    const t = setInterval(() => (now = Date.now()), 15_000);
    return () => clearInterval(t);
  });
  const slow = $derived(now - startedAt > 3 * 60_000);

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
    } catch {
      if (project) project = { ...project, error: 'Couldn’t retry. Try again in a moment.' };
    } finally {
      retrying = false;
    }
  }
</script>

<main class="page page-narrow">
  {#if missing}
    <h1>Video not found</h1>
    <p class="muted">It may have been deleted, or it expired after 24 hours.</p>
    <a class="btn btn-block" href="#/videos">Back to videos</a>
  {:else}
    <div class="head">
      <span class="frame" aria-hidden="true">
        {#if poster}
          <img src={poster} alt="" onerror={() => (posterFailed = true)} />
        {:else}
          <Icon name="play" size={18} />
        {/if}
      </span>
      <div class="titles">
        <h1>{status === 'failed' ? 'Couldn’t process this video' : 'Processing'}</h1>
        {#if project}<p class="name">{titleOf(project)}</p>{/if}
      </div>
    </div>

    {#if status !== 'failed' && status !== 'uploading'}
      <div class="overall">
        <div
          class="track"
          role="progressbar"
          aria-label="Overall progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(overall)}
        >
          <span class="fill" style:scale={`${overall / 100} 1`}></span>
        </div>
        <span class="pct tnum" aria-hidden="true">{Math.round(overall)}%</span>
      </div>
    {/if}

    <ol class="stages" aria-label="Progress">
      {#each STAGES as label, i (label)}
        {const state = $derived(i < stage ? 'done' : i === stage ? (status === 'failed' ? 'failed' : 'current') : 'todo')}
        <li class={state} aria-current={state === 'current' ? 'step' : undefined} data-state={state}>
          <span class="dot" aria-hidden="true">
            {#if state === 'done'}
              <svg class={['check', { draw: firstStage !== null && i >= firstStage }]} viewBox="0 0 24 24" width="16" height="16">
                <path d="M5 12.5 9.5 17 19 7.5" pathLength="1" />
              </svg>
            {:else if state === 'failed'}
              <Icon name="alert" size={18} />
            {/if}
          </span>
          <span class="label">
            <span>
              {label}
              <span class="visually-hidden">
                {state === 'done' ? '(done)' : state === 'current' ? '(in progress)' : state === 'failed' ? '(failed)' : ''}
              </span>
            </span>
            {#if state === 'failed'}
              <!-- The reason sits under the stage that failed. -->
              <span class="reason" role="alert">
                {project?.error || project?.job?.error || 'Something went wrong while processing this video. Try again.'}
              </span>
            {/if}
          </span>
        </li>
      {/each}
    </ol>

    {#if status === 'failed'}
      <div class="actions">
        {#if project?.retryable}
          <button class="btn btn-primary btn-block" type="button" onclick={retry} disabled={retrying}>Retry</button>
        {/if}
        <a class="btn btn-block" href="#/videos">Back to videos</a>
      </div>
    {:else if status === 'uploading'}
      <p class="muted">The upload didn’t finish. Go back and pick the same file to resume it.</p>
      <a class="btn btn-primary btn-block" href="#/videos">Back to videos</a>
    {:else}
      <p class="note" aria-live="polite">
        {#if offline}
          Connection lost. Trying again…
        {:else if slow}
          This is taking longer than usual. You can leave this page; processing carries on.
        {:else}
          Usually 1–2 minutes. The editor opens on its own when it’s ready.
        {/if}
      </p>
      <a class="btn btn-block" href="#/videos">Back to videos</a>
    {/if}
  {/if}
</main>

<style>
  .head {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    gap: var(--space-4);
    align-items: center;
  }
  /* Thumbnail at its real aspect on the dark stage. */
  .frame {
    display: grid;
    place-items: center;
    width: 3.5rem;
    height: 4.5rem;
    border-radius: var(--radius-md);
    background: var(--stage);
    color: color-mix(in oklch, var(--on-stage) 45%, transparent);
    overflow: hidden;
  }
  .frame img {
    width: 100%;
    height: 100%;
    object-fit: contain;
  }
  .titles {
    min-width: 0;
  }
  .titles h1 {
    margin: 0;
  }
  .name {
    margin: var(--space-1) 0 0;
    color: var(--text-muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .overall {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: var(--space-3);
    align-items: center;
    margin-top: var(--space-5);
  }
  .track {
    height: 6px;
    border-radius: var(--radius-pill);
    background: var(--fill-1);
    overflow: hidden;
  }
  .fill {
    display: block;
    height: 100%;
    border-radius: inherit;
    background: var(--accent);
    transform-origin: left center;
    scale: 0 1;
    /* CSS, not a JS tween: retargets smoothly on every poll and costs no first-load bytes. */
    transition: scale 400ms var(--ease-out);
  }
  .pct {
    min-width: 4ch;
    text-align: right;
    font-size: var(--text-sm);
    color: var(--text-muted);
  }

  /* Stage list: a vertical stepper. Dots: done (filled accent + check), current (spinning arc),
     todo (ring in --border-strong, ≥ 3:1), failed (danger + alert). */
  .stages {
    --dot: 28px;
    list-style: none;
    padding: 0;
    margin: var(--space-5) 0;
    display: grid;
    gap: var(--space-2);
  }
  .stages li {
    position: relative;
    display: flex;
    align-items: flex-start;
    gap: var(--space-3);
    min-height: var(--target);
    color: var(--text-muted);
  }
  /* Connector between dots. */
  .stages li:not(:last-child)::after {
    content: '';
    position: absolute;
    left: calc(var(--dot) / 2 - 1px);
    top: calc(var(--target) / 2 + var(--dot) / 2 + 3px);
    height: calc(100% + var(--space-2) - var(--dot) - 6px);
    width: 2px;
    border-radius: 1px;
    background: var(--border);
  }
  .stages li.done::after {
    background: var(--accent);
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
    position: relative;
    flex: none;
    display: inline-grid;
    place-items: center;
    width: var(--dot);
    height: var(--dot);
    margin-top: calc((var(--target) - var(--dot)) / 2);
    border-radius: 50%;
    border: 2px solid var(--border-strong);
  }
  .dot :global(.icon) {
    stroke-width: 2.5;
  }
  .done .dot {
    background: var(--accent);
    border-color: var(--accent);
    color: var(--accent-contrast);
  }
  .check {
    fill: none;
    stroke: currentColor;
    stroke-width: 3;
    stroke-linecap: round;
    stroke-linejoin: round;
  }
  .check path {
    stroke-dasharray: 1;
    stroke-dashoffset: 0;
  }
  .failed .dot {
    background: var(--danger);
    border-color: var(--danger);
    color: var(--on-status);
  }
  .current .dot {
    border-color: color-mix(in oklch, var(--accent) 22%, transparent);
  }
  .current .dot::before {
    content: '';
    position: absolute;
    inset: -2px;
    border-radius: 50%;
    border: 2px solid transparent;
    border-top-color: var(--accent);
  }
  @media (prefers-reduced-motion: no-preference) {
    .current .dot::before {
      animation: spin 0.9s linear infinite;
    }
    /* The one authored moment: each stage's check draws itself as it completes. */
    .check.draw path {
      animation: draw 300ms var(--ease-out) both;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .current .dot {
      border-color: var(--accent);
    }
    .current .dot::before {
      inset: 6px;
      border: 0;
      background: var(--accent);
    }
  }
  @keyframes spin {
    to {
      rotate: 1turn;
    }
  }
  @keyframes draw {
    from {
      stroke-dashoffset: 1;
    }
  }

  .note {
    color: var(--text-muted);
  }
  .label {
    display: grid;
    gap: var(--space-1);
    padding-block: calc((var(--target) - 1lh) / 2);
  }
  .reason {
    font-weight: 400;
    color: var(--text);
  }
  .actions {
    display: grid;
    gap: var(--space-2);
  }
</style>
