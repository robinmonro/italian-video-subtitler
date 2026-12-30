<script lang="ts">
  // Upload button + in-browser checks + chunked upload progress with Cancel.
  // `start(file)` is the one entry point: the file picker and the page drop target (Videos) use it.
  // `inline`: ≥ 768 px the button sits in the page title row (the parent is a grid with the
  // areas title / upload / below; this component's root then uses display: contents).
  import { api } from '../lib/api';
  import { router } from '../lib/router.svelte';
  import Icon from './Icon.svelte';

  // lib/upload.ts is loaded on demand (keeps ~1.3 KB gz out of the first-load chunk) and
  // prefetched shortly after mount, so picking a file never waits for it.
  type UploadLib = typeof import('../lib/upload');
  let lib: Promise<UploadLib> | undefined;
  const loadLib = () => (lib ??= import('../lib/upload').catch((e) => ((lib = undefined), Promise.reject(e))));
  $effect(() => {
    const t = setTimeout(() => loadLib().catch(() => {}), 1500);
    return () => clearTimeout(t);
  });

  let { onchange, inline = false }: { onchange?: () => void; inline?: boolean } = $props();

  let phase = $state<'idle' | 'checking' | 'uploading' | 'finishing'>('idle');
  let message = $state('');
  let resumed = $state(false);
  let sent = $state(0);
  let total = $state(0);
  let ctrl: AbortController | null = null;
  let current: { projectId: string; uploadId: string } | null = null;

  const busy = $derived(phase !== 'idle');
  const pct = $derived(total ? Math.floor((sent / total) * 100) : 0);

  function pick(e: Event) {
    const input = e.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    input.value = ''; // allow picking the same file again (resume)
    if (file) void start(file);
  }

  /** Check and upload one file, then open its processing screen. Ignored while busy. */
  export async function start(file: File) {
    if (busy) return;
    message = '';
    if (file.type && !file.type.startsWith('video/')) {
      message = 'That isn’t a video file. Pick an MP4 or MOV video.';
      return;
    }
    phase = 'checking';
    let up: UploadLib;
    try {
      up = await loadLib();
    } catch {
      message = 'Couldn’t start the upload: can’t reach the server. Check your connection, then try again.';
      phase = 'idle';
      return;
    }
    const reason = await up.checkFile(file);
    if (reason) {
      message = reason;
      phase = 'idle';
      return;
    }
    ctrl = new AbortController();
    sent = 0;
    total = file.size;
    resumed = false;
    phase = 'uploading';
    try {
      const id = await up.uploadFile(file, {
        signal: ctrl.signal,
        onStart: (projectId, uploadId, r) => {
          current = { projectId, uploadId };
          resumed = r;
        },
        onProgress: (s, t) => {
          sent = s;
          total = t;
          if (s >= t) phase = 'finishing';
        },
      });
      phase = 'idle';
      router.go(`/v/${id}/processing`);
    } catch (err) {
      phase = 'idle';
      if (ctrl?.signal.aborted) return;
      message = up.uploadErrorMessage(err);
      onchange?.();
    } finally {
      ctrl = null;
    }
  }

  async function cancel() {
    ctrl?.abort(new DOMException('Cancelled', 'AbortError'));
    const c = current;
    current = null;
    phase = 'idle';
    message = 'Upload cancelled.';
    if (c) {
      (await loadLib()).dropResume(c.uploadId);
      await api.del(`/projects/${c.projectId}`).catch(() => {});
    }
    onchange?.();
  }
</script>

<div class={['uploader', { inline }]}>
  <label class={['btn btn-primary upload', { disabled: busy }]} aria-disabled={busy}>
    {#if phase === 'checking'}Checking video…{:else if busy}Uploading…{:else}<Icon name="upload" />Upload video{/if}
    <input
      class="visually-hidden"
      type="file"
      accept="video/*"
      disabled={busy}
      aria-describedby="upload-help"
      onchange={pick}
    />
  </label>
  <p id="upload-help" class="note">
    Up to 3 minutes and 500&nbsp;MB. Videos are deleted 1&nbsp;week after upload.<span class="drop-hint"
      >{' '}You can also drop a video on this page.</span
    >
  </p>

  {#if phase === 'uploading' || phase === 'finishing' || message}
    <div class="below">
      {#if phase === 'uploading' || phase === 'finishing'}
        <div class="progress-row" data-testid="upload-progress">
          <div
            class="progress"
            role="progressbar"
            aria-label="Upload progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={pct}
          >
            <span class="progress-fill" style:scale={`${pct / 100} 1`}></span>
          </div>
          <span class="pct tnum" aria-live="polite">
            {phase === 'finishing' ? 'Finishing…' : `${resumed ? 'Resuming · ' : ''}${pct}%`}
          </span>
          <button class="btn btn-ghost" type="button" onclick={cancel} disabled={phase === 'finishing'}>Cancel</button>
        </div>
      {/if}
      {#if message}
        <p class="msg" role="alert"><Icon name="alert" size={18} />{message}</p>
      {/if}
    </div>
  {/if}
</div>

<style>
  .uploader {
    display: grid;
    gap: var(--space-2);
  }
  /* Not inline = the empty state: a centred column under the illustration. */
  .uploader:not(.inline) {
    justify-items: center;
    text-align: center;
  }
  .upload {
    width: 100%;
    min-height: 3rem;
    cursor: pointer;
  }
  .upload:focus-within {
    outline: 2px solid var(--focus);
    outline-offset: 2px;
  }
  .upload.disabled {
    opacity: 0.55;
    cursor: progress;
  }
  .note {
    margin: 0;
    font-size: var(--text-sm);
    color: var(--text-muted);
  }
  .drop-hint {
    display: none;
  }
  .below {
    justify-self: stretch;
    display: grid;
    gap: var(--space-2);
    margin-top: var(--space-1);
    text-align: start;
  }
  .progress-row {
    display: grid;
    grid-template-columns: 1fr auto auto;
    gap: var(--space-3);
    align-items: center;
  }
  /* .progress / .progress-fill: app.css. CSS, not a JS tween: retargets smoothly on every
     update and costs no first-load bytes. */
  .progress-fill {
    transition: scale 300ms var(--ease-out);
  }
  .pct {
    min-width: 4.5ch;
    text-align: right;
    font-size: var(--text-sm);
    color: var(--text-muted);
  }
  .msg {
    display: flex;
    gap: var(--space-2);
    align-items: flex-start;
    margin: 0;
    font-size: var(--text-sm);
    color: var(--text);
  }
  .msg :global(.icon) {
    flex: none;
    margin-top: 1px;
    padding: 1px;
    border-radius: 50%;
    background: var(--danger-soft);
    color: var(--danger);
  }

  @media (min-width: 768px) {
    .uploader {
      max-width: 28rem;
      margin-inline: auto;
    }
    .upload {
      width: auto;
      min-height: var(--target);
    }
    /* In the title row: the button goes right of the heading, the rest spans below it. */
    .uploader.inline {
      display: contents;
    }
    .inline .upload {
      grid-area: upload;
      justify-self: end;
      align-self: center;
    }
    .inline .note {
      grid-area: note;
    }
    .inline .below {
      grid-area: below;
      max-width: 28rem;
    }
  }
  @media (min-width: 768px) and (hover: hover) and (pointer: fine) {
    .drop-hint {
      display: inline;
    }
  }
</style>
