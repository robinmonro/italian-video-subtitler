<script lang="ts">
  // Export progress (#/v/:id/export/:rid): polls the render every 1.5 s while the tab is visible,
  // then offers Download (attachment link) and Share (Web Share with the file, where supported).
  import { Tween, prefersReducedMotion } from 'svelte/motion';
  import { cubicOut } from 'svelte/easing';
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
  /** What the result preview plays: the share blob when we already fetched it, else the URL. */
  let videoSrc = $state<string | null>(null);
  let objectUrl: string | null = null;
  /** Play the ready moment (check draws, one ring pulse) once per render. */
  let celebrate = $state(false);
  let posterFailed = $state(false);

  const phase = $derived(status?.state ?? 'queued');
  const pct = $derived(Math.round((status?.progress ?? 0) * 100));
  const label = $derived(phase === 'queued' ? 'Waiting to start…' : 'Burning the captions into your video…');
  const bar = new Tween(0, { duration: 400, easing: cubicOut });
  $effect(() => {
    void bar.set(pct, { duration: prefersReducedMotion.current ? 0 : 400 });
  });
  /** The server's reason, when it adds something to "The render didn't work". */
  const detail = $derived.by(() => {
    const e = status?.error?.trim();
    return e && !/fail|didn.t work|try again|sorry/i.test(e) ? e : '';
  });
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
    videoSrc = null;
    celebrate = false;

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
      if (status?.state === 'done') ready(r);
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
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      objectUrl = null;
    };
  });

  function ready(r: string) {
    const key = `export-celebrated:${r}`;
    try {
      if (!sessionStorage.getItem(key)) {
        sessionStorage.setItem(key, '1');
        celebrate = true;
      }
    } catch {
      celebrate = true;
    }
    if (canShareFiles()) void prepareShare(r);
    else videoSrc = downloadUrl(r);
  }

  /** Fetch the file once for Web Share; the preview then plays the same blob. */
  async function prepareShare(r: string) {
    try {
      const res = await fetch(downloadUrl(r), { credentials: 'same-origin' });
      if (!res.ok) throw new Error(String(res.status));
      const blob = await res.blob();
      const name = /filename="?([^";]+)"?/.exec(res.headers.get('content-disposition') ?? '')?.[1];
      const file = new File([blob], name ?? 'video_subtitled.mp4', { type: 'video/mp4' });
      if (r !== rid) return;
      if (navigator.canShare?.({ files: [file] })) shareFile = file;
      objectUrl = URL.createObjectURL(file);
      videoSrc = objectUrl;
    } catch {
      /* no Share button; Download still works */
      if (r === rid) videoSrc = downloadUrl(r);
    }
  }

  async function share() {
    if (!shareFile) return;
    shareError = '';
    try {
      await navigator.share({ files: [shareFile] });
    } catch (e) {
      if (!(e instanceof DOMException && e.name === 'AbortError')) {
        shareError = 'Sharing didn’t work. Use Download instead.';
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
  {#if gone}
    <h1>Export expired</h1>
    <p role="alert">This export is no longer available. Exports are deleted after 24 hours; render it again from the editor.</p>
    <a class="btn btn-primary btn-block" href={editorHref}>Back to editor</a>
  {:else if phase === 'failed'}
    <h1>Export failed</h1>
    <div class="problem" role="alert">
      <span class="problem-icon" aria-hidden="true"><Icon name="alert" size={18} /></span>
      <p>
        The render didn’t work.{#if detail}{' '}{detail}{/if} Try again, or go back to the editor to change the export settings.
        {#if error}<span class="error">{error}</span>{/if}
      </p>
    </div>
    <div class="actions">
      <button class="btn btn-primary btn-block" type="button" disabled={retrying} onclick={retry}>
        {retrying ? 'Starting…' : 'Try again'}
      </button>
      <a class="btn btn-block" href={editorHref}>Back to editor</a>
    </div>
  {:else}
    <a class="btn btn-ghost back" href={editorHref}><Icon name="chevron-left" />Back to editor</a>
    {#if phase === 'done'}
      <div class="ready-head">
        <span class={['badge', { celebrate }]} aria-hidden="true">
          <svg viewBox="0 0 24 24" width="20" height="20"><path d="M5 12.5 9.5 17 19 7.5" pathLength="1" /></svg>
        </span>
        <h1>Your video is ready</h1>
      </div>
      <p class="visually-hidden" role="status">Your video is ready.</p>
      <div class="stage">
        {#if videoSrc}
          <video src={videoSrc} muted loop playsinline autoplay preload="auto" aria-label="Preview of your video"></video>
        {/if}
      </div>
      <div class={['actions', { pair: !!shareFile }]}>
        <a class="btn btn-primary" href={downloadUrl(rid)} download data-testid="download"><Icon name="download" />Download</a>
        {#if shareFile}
          <button class="btn" type="button" onclick={share}><Icon name="share" />Share</button>
        {/if}
      </div>
      {#if shareError}<p class="error" role="alert">{shareError}</p>{/if}
      <p class="hint">The file is kept for 24 hours.</p>
    {:else}
      <h1>Exporting your video</h1>
      <p class="muted" role="status">{label}</p>
      <div class="overall">
        <div
          class="track"
          role="progressbar"
          aria-label="Render progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct}
        >
          <span class="fill" style:scale={`${bar.current / 100} 1`}></span>
        </div>
        <span class="pct tnum" aria-hidden="true">{Math.round(bar.current)}%</span>
      </div>
      <!-- The same stage the result will play on: the clip's poster, dimmed, until it's ready. -->
      <div class="stage">
        {#if !posterFailed}
          <img class="poster" src={`/api/projects/${encodeURIComponent(id)}/poster.jpg`} alt="" onerror={() => (posterFailed = true)} />
        {/if}
      </div>
      {#if error}<p class="muted">{error}</p>{/if}
      <p class="hint">You can leave this page; the render keeps going.</p>
    {/if}
  {/if}
</main>

<style>
  h1 {
    margin: 0 0 var(--space-2);
  }
  .back {
    gap: var(--space-1);
    margin: 0 0 var(--space-4) calc(-1 * var(--space-3));
    padding-inline: var(--space-2) var(--space-3);
    color: var(--text-muted);
  }

  .overall {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: var(--space-3);
    align-items: center;
    margin: var(--space-4) 0;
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
  }
  .pct {
    min-width: 4ch;
    text-align: right;
    font-size: var(--text-sm);
    color: var(--text-muted);
  }
  .hint {
    margin-top: var(--space-3);
    font-size: var(--text-sm);
    color: var(--text-muted);
  }

  /* Ready: badge + heading, the result playing on the stage, the actions. */
  .ready-head {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    margin-bottom: var(--space-4);
  }
  .ready-head h1 {
    margin: 0;
  }
  .badge {
    position: relative;
    flex: none;
    display: inline-grid;
    place-items: center;
    width: 2rem;
    height: 2rem;
    border-radius: 50%;
    background: var(--accent);
    color: var(--accent-contrast);
  }
  .badge svg {
    fill: none;
    stroke: currentColor;
    stroke-width: 2.75;
    stroke-linecap: round;
    stroke-linejoin: round;
  }
  .badge path {
    stroke-dasharray: 1;
    stroke-dashoffset: 0;
  }
  .badge::after {
    content: '';
    position: absolute;
    inset: 0;
    border-radius: 50%;
    border: 2px solid var(--accent);
    opacity: 0;
    pointer-events: none;
  }
  /* The one celebration (once per render): the check draws, one soft ring pulse. Reduced motion:
     the check just fades in, no ring. */
  @media (prefers-reduced-motion: no-preference) {
    .badge.celebrate {
      animation: pop 360ms var(--ease-out) both;
    }
    .badge.celebrate path {
      animation: draw 300ms var(--ease-out) 120ms both;
    }
    .badge.celebrate::after {
      animation: ring 600ms var(--ease-out) 120ms;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .badge.celebrate {
      animation: fade-in var(--dur) var(--ease-out) both;
    }
  }
  @keyframes pop {
    from {
      opacity: 0;
      scale: 0.9;
    }
  }
  @keyframes draw {
    from {
      stroke-dashoffset: 1;
    }
  }
  @keyframes ring {
    from {
      opacity: 0.5;
      scale: 1;
    }
    to {
      opacity: 0;
      scale: 1.7;
    }
  }
  @keyframes fade-in {
    from {
      opacity: 0;
    }
  }

  .stage {
    display: grid;
    place-items: center;
    height: min(52dvh, 28rem);
    margin-bottom: var(--space-4);
    border-radius: var(--radius-lg);
    background: var(--stage);
    overflow: hidden;
  }
  .stage video {
    max-width: 100%;
    max-height: 100%;
    width: auto;
    height: auto;
  }
  .poster {
    width: 100%;
    height: 100%;
    object-fit: contain;
    opacity: 0.35;
  }

  .actions {
    display: grid;
    gap: var(--space-2);
  }
  .actions.pair {
    grid-template-columns: 1fr 1fr;
  }

  .problem {
    display: flex;
    gap: var(--space-3);
    align-items: flex-start;
    margin: var(--space-3) 0 var(--space-5);
  }
  .problem p {
    margin: 0;
    padding-top: 3px;
  }
  .problem-icon {
    flex: none;
    display: inline-grid;
    place-items: center;
    width: 28px;
    height: 28px;
    border-radius: 50%;
    background: var(--danger-soft);
    color: var(--danger);
  }
  .error {
    display: block;
    margin-top: var(--space-2);
    color: var(--danger);
  }
</style>
