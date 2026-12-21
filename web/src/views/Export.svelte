<script lang="ts">
  // Export progress (#/v/:id/export/:rid): polls the render every 1.5 s while the tab is visible,
  // then offers Download (attachment link) and Share (Web Share with the file, where supported).
  import { ApiError } from '../lib/api';
  import { downloadUrl, exportOf, getRender, renderError, startRender, type RenderStatus } from '../lib/renders';
  import { router } from '../lib/router.svelte';
  import Icon from '../components/Icon.svelte';

  let { id, rid }: { id: string; rid: string } = $props();

  const POLL_MS = 1500;

  let status = $state<RenderStatus | null>(null);
  let error = $state('');
  let gone = $state(false);
  let retrying = $state(false);
  let shareFile = $state<File | null>(null);
  let shareError = $state('');

  const phase = $derived(status?.state ?? 'queued');
  const pct = $derived(Math.round((status?.progress ?? 0) * 100));
  const label = $derived(
    phase === 'queued' ? 'Waiting to start…' : phase === 'rendering' ? `Rendering… ${pct}%` : '',
  );
  const editorHref = $derived(`#/v/${encodeURIComponent(id)}`);

  /** True if this browser can share a video file (checked with an empty stand-in file). */
  function canShareFiles(): boolean {
    try {
      const probe = new File([], 'video.mp4', { type: 'video/mp4' });
      return typeof navigator.share === 'function' && !!navigator.canShare?.({ files: [probe] });
    } catch {
      return false;
    }
  }

  $effect(() => {
    const r = rid;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let ctl: AbortController | undefined;
    let stopped = false;
    status = null;
    gone = false;
    shareFile = null;

    async function poll() {
      clearTimeout(timer);
      if (stopped || document.hidden) return;
      ctl = new AbortController();
      try {
        status = await getRender(r, ctl.signal);
        error = '';
      } catch (e) {
        if (e instanceof DOMException && e.name === 'AbortError') return;
        if (e instanceof ApiError && e.status === 404) {
          gone = true;
          return;
        }
        error = 'Connection problem — still trying…';
      }
      if (status?.state === 'done') void prepareShare(r);
      else if (status?.state !== 'failed' && !stopped) timer = setTimeout(poll, POLL_MS);
    }

    const onVisibility = () => {
      if (!document.hidden && status?.state !== 'done' && status?.state !== 'failed') void poll();
    };
    document.addEventListener('visibilitychange', onVisibility);
    void poll();
    return () => {
      stopped = true;
      clearTimeout(timer);
      ctl?.abort();
      document.removeEventListener('visibilitychange', onVisibility);
    };
  });

  async function prepareShare(r: string) {
    if (!canShareFiles()) return;
    try {
      const res = await fetch(downloadUrl(r), { credentials: 'same-origin' });
      if (!res.ok) return;
      const blob = await res.blob();
      const name = /filename="?([^";]+)"?/.exec(res.headers.get('content-disposition') ?? '')?.[1];
      const file = new File([blob], name ?? 'video_subtitled.mp4', { type: 'video/mp4' });
      if (r === rid && navigator.canShare?.({ files: [file] })) shareFile = file;
    } catch {
      /* no Share button; Download still works */
    }
  }

  async function share() {
    if (!shareFile) return;
    shareError = '';
    try {
      await navigator.share({ files: [shareFile] });
    } catch (e) {
      if (!(e instanceof DOMException && e.name === 'AbortError')) {
        shareError = 'Sharing did not work. Use Download instead.';
      }
    }
  }

  async function retry() {
    retrying = true;
    error = '';
    try {
      const r = await startRender(id, exportOf(rid));
      router.go(`/v/${encodeURIComponent(id)}/export/${encodeURIComponent(r.id)}`, true);
    } catch (e) {
      error = renderError(e);
    } finally {
      retrying = false;
    }
  }
</script>

<main class="page page-narrow">
  <a class="btn back" href={editorHref}><Icon name="chevron-left" />Back to editor</a>
  <h1>Export</h1>

  {#if gone}
    <p role="alert">This export is no longer available. Exports are deleted after 24 hours.</p>
    <a class="btn btn-primary btn-block" href={editorHref}>Back to editor</a>
  {:else if phase === 'failed'}
    <div role="alert">
      <p>The render didn't work.</p>
      {#if status?.error}<p class="muted">{status.error}</p>{/if}
    </div>
    {#if error}<p class="error">{error}</p>{/if}
    <div class="actions">
      <button class="btn btn-primary btn-block" type="button" disabled={retrying} onclick={retry}>
        {retrying ? 'Starting…' : 'Try again'}
      </button>
      <a class="btn btn-block" href={editorHref}>Back to editor</a>
    </div>
  {:else if phase === 'done'}
    <p class="done" role="status">Your video is ready.</p>
    <div class="actions">
      <a class="btn btn-primary btn-block" href={downloadUrl(rid)} download data-testid="download"><Icon name="download" />Download</a>
      {#if shareFile}
        <button class="btn btn-block" type="button" onclick={share}><Icon name="share" />Share</button>
      {/if}
      {#if shareError}<p class="error" role="alert">{shareError}</p>{/if}
      <a class="btn btn-block" href={editorHref}>Back to editor</a>
    </div>
  {:else}
    <p class="muted" role="status">{label}</p>
    <progress class="bar" max="100" value={pct} aria-label="Render progress">{pct}%</progress>
    {#if error}<p class="muted">{error}</p>{/if}
    <p class="muted">You can leave this page; the render keeps going.</p>
  {/if}
</main>

<style>
  h1 {
    margin-top: var(--space-4);
  }
  .back {
    gap: var(--space-1);
    padding-left: var(--space-2);
  }
  .bar {
    width: 100%;
    height: 12px;
    margin: var(--space-2) 0 var(--space-4);
    accent-color: var(--accent);
  }
  .actions {
    display: grid;
    gap: var(--space-3);
  }
  .done {
    font-size: var(--text-lg);
  }
  .error {
    margin: 0;
    color: var(--danger);
  }
</style>
