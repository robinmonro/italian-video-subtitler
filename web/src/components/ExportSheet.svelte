<script lang="ts">
  // Export bottom sheet (docs/WEBSITE_PLAN.md §4 Screen 6): captions Both / Italian / English and
  // Render up front; everything else under "More options". Settings live in doc.export/doc.style
  // (changed through the Editor store, so they are undoable and autosaved).
  import { api } from '../lib/api';
  import { costs } from '../lib/costs.svelte';
  import type { Editor, ExportSettings } from '../lib/editor.svelte';
  import { previewFrame, renderError, startRender } from '../lib/renders';
  import { router } from '../lib/router.svelte';

  let {
    id,
    editor,
    onclose,
    flush,
  }: {
    id: string;
    editor: Editor;
    onclose: () => void;
    /** Save pending edits before rendering (autosave flush); false = still unsaved. */
    flush?: () => Promise<boolean>;
  } = $props();

  const CAPTIONS = [
    ['both', 'Both'],
    ['it', 'Italian'],
    ['en', 'English'],
  ] as const;
  const ASPECTS = [
    ['source', 'Source (as filmed)'],
    ['9:16', '9:16 (Reels)'],
    ['4:5', '4:5 (Feed)'],
    ['1:1', '1:1 (Grid)'],
    ['16:9', '16:9 (YouTube)'],
  ] as const;
  const POSITIONS = [
    ['bottom', 'Bottom'],
    ['top', 'Top'],
    ['custom', 'Custom'],
  ] as const;
  const CUSTOM_Y = 0.8;

  let dlg: HTMLDialogElement;
  let busy = $state(false);
  let error = $state('');
  let notice = $state('');
  let correctionsOn = $state(false);
  let correctionsBusy = $state(false);
  let previewUrl: string | null = $state(null);
  let previewBusy = $state(false);
  let previewError = $state('');
  let previewAbort: AbortController | undefined;

  const exp = $derived(editor.doc.export);
  const style = $derived(editor.doc.style);
  const position = $derived(style.y != null ? 'custom' : style.position === 'top' ? 'top' : 'bottom');
  const blocked = $derived(costs.blocked);

  $effect(() => costs.start());

  $effect(() => {
    dlg.showModal();
    return () => {
      previewAbort?.abort();
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      if (dlg.open) dlg.close();
    };
  });

  function close() {
    dlg.close();
  }

  function onBackdrop(e: MouseEvent) {
    if (e.target === dlg) close();
  }

  function setPosition(p: string) {
    if (p === 'custom') editor.setStyle({ y: style.y ?? CUSTOM_Y });
    else editor.setStyle({ position: p, y: null });
  }

  async function render() {
    if (busy || blocked) return;
    busy = true;
    error = '';
    try {
      if (flush && !(await flush())) {
        error = "Your latest edits aren't saved yet. Check your connection, then try again.";
        return;
      }
      const r = await startRender(id, $state.snapshot(editor.doc.export) as ExportSettings);
      router.go(`/v/${encodeURIComponent(id)}/export/${encodeURIComponent(r.id)}`);
    } catch (e) {
      error = renderError(e);
      if (blocked || (e as { status?: number }).status === 402) void costs.refresh();
    } finally {
      busy = false;
    }
  }

  async function runCorrections() {
    correctionsBusy = true;
    notice = '';
    try {
      await api.post(`/projects/${encodeURIComponent(id)}/corrections`, {});
      notice = 'Corrections are running. The marks appear in the Italian lines in about a minute.';
    } catch {
      notice = 'Could not start corrections. Try again.';
    } finally {
      correctionsBusy = false;
    }
  }

  async function preview() {
    previewAbort?.abort();
    const ctl = (previewAbort = new AbortController());
    previewBusy = true;
    previewError = '';
    try {
      const blob = await previewFrame(
        id,
        editor.currentTime,
        $state.snapshot(editor.doc.export) as ExportSettings,
        $state.snapshot(editor.doc.style),
        ctl.signal,
      );
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      previewUrl = URL.createObjectURL(blob);
    } catch (e) {
      if (!(e instanceof DOMException && e.name === 'AbortError')) {
        previewError = e instanceof Error ? e.message : 'Could not make a preview.';
      }
    } finally {
      if (previewAbort === ctl) previewBusy = false;
    }
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog
  bind:this={dlg}
  class="sheet"
  aria-labelledby="export-title"
  data-testid="export-sheet"
  onclose={onclose}
  onclick={onBackdrop}
>
  <div class="inner">
    <div class="head">
      <h2 id="export-title">Export</h2>
      <button class="btn" type="button" onclick={close}>Close</button>
    </div>

    <fieldset class="seg-group">
      <legend>Captions</legend>
      <div class="seg">
        {#each CAPTIONS as [value, label] (value)}
          <label class="seg-item">
            <input
              class="visually-hidden"
              type="radio"
              name="export-captions"
              {value}
              checked={exp.captions === value}
              onchange={() => editor.setExport({ captions: value })}
            />
            <span>{label}</span>
          </label>
        {/each}
      </div>
    </fieldset>

    <button
      class="btn btn-primary btn-block render"
      type="button"
      disabled={blocked || busy}
      aria-describedby={blocked ? 'export-blocked' : undefined}
      onclick={render}
    >
      {busy ? 'Starting…' : 'Render'}
    </button>
    {#if blocked}
      <p id="export-blocked" class="muted">
        This month's budget is used up, so rendering is paused until next month.
      </p>
    {/if}
    {#if error}<p class="error" role="alert">{error}</p>{/if}

    <details class="more">
      <summary>More options</summary>
      <div class="opts">

      <div class="field">
        <label for="export-aspect">Framing</label>
        <select
          id="export-aspect"
          value={exp.aspect}
          onchange={(e) => editor.setExport({ aspect: e.currentTarget.value })}
        >
          {#each ASPECTS as [value, label] (value)}
            <option {value}>{label}</option>
          {/each}
        </select>
      </div>

      {#if exp.aspect !== 'source'}
        <fieldset class="seg-group">
          <legend>Fill the empty space with</legend>
          <div class="seg">
            {#each [['blur', 'Blur'], ['color', 'Colour']] as [value, label] (value)}
              <label class="seg-item">
                <input
                  class="visually-hidden"
                  type="radio"
                  name="export-fill"
                  {value}
                  checked={exp.fill === value}
                  onchange={() => editor.setExport({ fill: value })}
                />
                <span>{label}</span>
              </label>
            {/each}
          </div>
          {#if exp.fill === 'color'}
            <label class="row">
              <span>Colour</span>
              <input
                class="swatch"
                type="color"
                value={exp.fill_color.toLowerCase()}
                oninput={(e) => editor.setExport({ fill_color: e.currentTarget.value })}
              />
            </label>
          {/if}
        </fieldset>
      {/if}

      <div class="field">
        <label for="export-size">Caption size <output for="export-size">{style.size.toFixed(2)}×</output></label>
        <input
          id="export-size"
          class="range"
          type="range"
          min="0.6"
          max="1.6"
          step="0.05"
          value={style.size}
          oninput={(e) => editor.setStyle({ size: Number(e.currentTarget.value) })}
        />
      </div>

      <fieldset class="seg-group">
        <legend>Caption position</legend>
        <div class="seg">
          {#each POSITIONS as [value, label] (value)}
            <label class="seg-item">
              <input
                class="visually-hidden"
                type="radio"
                name="export-position"
                {value}
                checked={position === value}
                onchange={() => setPosition(value)}
              />
              <span>{label}</span>
            </label>
          {/each}
        </div>
        {#if position === 'custom'}
          <label class="visually-hidden" for="export-y">Height on screen</label>
          <input
            id="export-y"
            class="range"
            type="range"
            min="0.05"
            max="0.95"
            step="0.01"
            value={style.y ?? CUSTOM_Y}
            aria-valuetext={`${Math.round((style.y ?? CUSTOM_Y) * 100)}% from the top`}
            oninput={(e) => editor.setStyle({ y: Number(e.currentTarget.value) })}
          />
          <p class="muted hint"><span>Top</span><span>Bottom</span></p>
        {/if}
      </fieldset>

      <label class="toggle">
        <input class="visually-hidden" type="checkbox" role="switch" bind:checked={correctionsOn} />
        <span class="switch" aria-hidden="true"></span>
        <span>Mark Italian mistakes (corrections)</span>
      </label>
      {#if correctionsOn}
        <div class="sub">
          <p class="muted">This re-runs corrections on the Italian lines. Existing marks may change.</p>
          <button class="btn" type="button" disabled={correctionsBusy} onclick={runCorrections}>
            {correctionsBusy ? 'Starting…' : 'Run corrections'}
          </button>
        </div>
      {/if}

      <label class="toggle">
        <input
          class="visually-hidden"
          type="checkbox"
          role="switch"
          checked={exp.whatsapp}
          onchange={(e) => editor.setExport({ whatsapp: e.currentTarget.checked })}
        />
        <span class="switch" aria-hidden="true"></span>
        <span>Also make a WhatsApp-friendly copy (smaller, 720p)</span>
      </label>

      <div class="preview">
        <button class="btn btn-block" type="button" disabled={previewBusy} onclick={preview}>
          {previewBusy ? 'Making preview…' : 'Preview frame'}
        </button>
        {#if previewError}<p class="error" role="alert">{previewError}</p>{/if}
        {#if previewUrl}
          <img src={previewUrl} alt="Preview of the exported frame at the playhead" data-testid="export-preview" />
        {/if}
      </div>
      </div>
    </details>

    <p class="status" role="status" data-testid="export-notice">{notice}</p>
  </div>
</dialog>

<style>
  .sheet {
    margin: auto auto 0;
    width: 100%;
    max-width: 34rem;
    max-height: 92dvh;
    padding: 0;
    border: 1px solid var(--border);
    border-bottom: 0;
    border-radius: var(--radius-lg) var(--radius-lg) 0 0;
    background: var(--bg);
    color: var(--text);
    overflow-y: auto;
    overscroll-behavior: contain;
  }
  .sheet::backdrop {
    background: rgb(0 0 0 / 0.45);
  }
  .inner {
    display: grid;
    gap: var(--space-4);
    padding: var(--space-4);
    padding-bottom: max(var(--space-4), env(safe-area-inset-bottom));
  }
  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
  .head h2 {
    margin: 0;
  }
  fieldset {
    margin: 0;
    padding: 0;
    border: 0;
    min-width: 0;
  }
  legend,
  .field label {
    margin-bottom: var(--space-2);
    font-weight: 600;
  }
  .field {
    margin-bottom: 0;
  }
  .seg {
    display: flex;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-md);
    overflow: hidden;
  }
  .seg-item {
    position: relative;
    flex: 1;
    display: flex;
    align-items: center;
    justify-content: center;
    min-height: var(--target);
    padding: 0 var(--space-2);
    background: var(--surface);
    cursor: pointer;
    text-align: center;
  }
  .seg-item + .seg-item {
    border-left: 1px solid var(--border);
  }
  .seg-item:has(input:checked) {
    background: var(--accent);
    color: var(--accent-contrast);
    font-weight: 600;
  }
  .seg-item:has(input:focus-visible),
  .toggle:has(input:focus-visible) .switch {
    outline: 3px solid var(--focus);
    outline-offset: -3px;
  }
  .render {
    font-size: var(--text-lg);
    min-height: 52px;
  }
  .error {
    margin: 0;
    color: var(--danger);
  }
  .opts {
    display: grid;
    gap: var(--space-4);
    padding-top: var(--space-2);
  }
  summary {
    display: flex;
    align-items: center;
    min-height: var(--target);
    cursor: pointer;
    font-weight: 600;
  }
  select {
    height: var(--target);
    min-height: var(--target);
    padding: 0 var(--space-3);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-md);
    background: var(--bg);
    color: var(--text);
    font: inherit;
  }
  .range {
    width: 100%;
    height: var(--target);
    margin: 0;
    accent-color: var(--accent);
  }
  .hint {
    display: flex;
    justify-content: space-between;
    margin: 0;
    font-size: var(--text-sm);
  }
  .row {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    margin-top: var(--space-3);
  }
  .swatch {
    width: 64px;
    height: var(--target);
    padding: 2px;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: var(--bg);
  }
  .toggle {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-height: var(--target);
    cursor: pointer;
  }
  .switch {
    flex: none;
    position: relative;
    width: 44px;
    height: 26px;
    border-radius: var(--radius-pill);
    background: var(--surface-2);
    border: 1px solid var(--border-strong);
    transition: background var(--dur-fast) var(--ease);
  }
  .switch::after {
    content: '';
    position: absolute;
    top: 2px;
    left: 2px;
    width: 20px;
    height: 20px;
    border-radius: 50%;
    background: var(--bg);
    box-shadow: 0 1px 2px rgb(0 0 0 / 0.3);
    transition: transform var(--dur-fast) var(--ease);
  }
  .toggle:has(input:checked) .switch {
    background: var(--accent);
    border-color: var(--accent);
  }
  .toggle:has(input:checked) .switch::after {
    transform: translateX(18px);
  }
  .sub {
    display: grid;
    gap: var(--space-2);
    padding-left: calc(44px + var(--space-3));
  }
  .sub p {
    margin: 0;
  }
  .preview {
    display: grid;
    gap: var(--space-3);
  }
  .preview img {
    width: 100%;
    max-height: 50dvh;
    object-fit: contain;
    border-radius: var(--radius-md);
    background: var(--surface);
  }
  .status {
    margin: 0;
  }
</style>
