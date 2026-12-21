<script lang="ts">
  // Big Upload button + in-browser checks + chunked upload progress with Cancel.
  import { api } from '../lib/api';
  import { costs } from '../lib/costs.svelte';
  import { router } from '../lib/router.svelte';
  import { checkFile, dropResume, uploadErrorMessage, uploadFile } from '../lib/upload';

  let { onchange }: { onchange?: () => void } = $props();

  let phase = $state<'idle' | 'checking' | 'uploading' | 'finishing'>('idle');
  let message = $state('');
  let resumed = $state(false);
  let sent = $state(0);
  let total = $state(0);
  let ctrl: AbortController | null = null;
  let current: { projectId: string; uploadId: string } | null = null;

  const busy = $derived(phase !== 'idle');
  const disabled = $derived(costs.blocked || busy);
  const pct = $derived(total ? Math.floor((sent / total) * 100) : 0);

  async function pick(e: Event) {
    const input = e.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    input.value = ''; // allow picking the same file again (resume)
    if (!file || disabled) return;
    message = '';
    phase = 'checking';
    const reason = await checkFile(file);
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
      const id = await uploadFile(file, {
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
      message = uploadErrorMessage(err);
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
      dropResume(c.uploadId);
      await api.del(`/projects/${c.projectId}`).catch(() => {});
    }
    onchange?.();
  }
</script>

<div class="uploader">
  <label class={["btn btn-primary btn-block upload", { disabled }]} aria-disabled={disabled}>
    {#if phase === 'checking'}Checking video…{:else if busy}Uploading…{:else}Upload video{/if}
    <input
      class="visually-hidden"
      type="file"
      accept="video/*"
      {disabled}
      aria-describedby="upload-help"
      onchange={pick}
    />
  </label>
  {#if costs.blocked}
    <p id="upload-help" class="note warn" role="status">
      This month's budget is used up, so uploads are paused until next month. Existing videos can
      still be edited.
    </p>
  {:else}
    <p id="upload-help" class="muted note">Up to 3 minutes and 500 MB. Videos are deleted 24 h after upload.</p>
  {/if}

  {#if phase === 'uploading' || phase === 'finishing'}
    <div class="progress-row" data-testid="upload-progress">
      <progress max="100" value={pct} aria-label="Upload progress">{pct}%</progress>
      <span class="pct" aria-live="polite">
        {phase === 'finishing' ? 'Finishing…' : `${resumed ? 'Resuming · ' : ''}${pct}%`}
      </span>
      <button class="btn" type="button" onclick={cancel} disabled={phase === 'finishing'}>Cancel</button>
    </div>
  {/if}
  {#if message}
    <p class="msg" role="alert">{message}</p>
  {/if}
</div>

<style>
  /* Desktop: the upload button and its progress keep phone proportions, not the page width. */
  @media (min-width: 768px) {
    .uploader {
      max-width: 28rem;
    }
  }
  .upload {
    min-height: 56px;
    font-size: var(--text-lg);
    cursor: pointer;
  }
  .upload:focus-within {
    outline: 3px solid var(--focus);
    outline-offset: 2px;
  }
  .upload.disabled {
    opacity: 0.5;
    cursor: not-allowed;
    filter: none;
  }
  .note {
    margin: var(--space-2) 0 0;
    font-size: var(--text-sm);
  }
  .warn {
    color: var(--warn);
  }
  .progress-row {
    display: grid;
    grid-template-columns: 1fr auto auto;
    gap: var(--space-3);
    align-items: center;
    margin-top: var(--space-3);
  }
  progress {
    width: 100%;
    height: 10px;
    accent-color: var(--accent);
  }
  .pct {
    font-variant-numeric: tabular-nums;
    min-width: 4.5ch;
    text-align: right;
  }
  .msg {
    margin: var(--space-3) 0 0;
    padding: var(--space-3);
    border-radius: var(--radius-md);
    background: var(--surface);
    border-left: 4px solid var(--danger);
  }
</style>
