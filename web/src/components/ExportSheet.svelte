<script lang="ts">
  // Export bottom sheet (docs/WEBSITE_PLAN.md §4 Screen 6): captions Both / Italian / English and
  // Render up front; everything else under "More options". Settings live in doc.export/doc.style
  // (changed through the Editor store, so they are undoable and autosaved).
  import { api } from '../lib/api';
  import type { Editor, ExportSettings } from '../lib/editor.svelte';
  import { previewFrame, renderError, startRender } from '../lib/renders';
  import { router } from '../lib/router.svelte';
  import Icon from './Icon.svelte';
  import Sheet from './Sheet.svelte';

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
  const FILLS = [
    ['blur', 'Blur'],
    ['color', 'Colour'],
  ] as const;
  const CUSTOM_Y = 0.8;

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
  $effect(() => () => {
    previewAbort?.abort();
    if (previewUrl) URL.revokeObjectURL(previewUrl);
  });

  function setPosition(p: string) {
    if (p === 'custom') editor.setStyle({ y: style.y ?? CUSTOM_Y });
    else editor.setStyle({ position: p, y: null });
  }

  async function render() {
    if (busy) return;
    busy = true;
    error = '';
    try {
      if (flush && !(await flush())) {
        error = 'Your latest edits aren’t saved yet. Check your connection, then try again.';
        return;
      }
      const r = await startRender(id, $state.snapshot(editor.doc.export) as ExportSettings);
      router.go(`/v/${encodeURIComponent(id)}/export/${encodeURIComponent(r.id)}`);
    } catch (e) {
      error = renderError(e);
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
      notice = 'Couldn’t start corrections. Try again.';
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
        previewError = e instanceof Error ? e.message : 'Couldn’t make a preview. Try again.';
      }
    } finally {
      if (previewAbort === ctl) previewBusy = false;
    }
  }
</script>


{#snippet segmented(
  name: string,
  options: readonly (readonly [string, string])[],
  value: string,
  set: (v: string) => void,
)}
  <!-- Radios + labels (E2E and screen readers see a radio group); the raised pill is one
       element that slides to the checked option. -->
  <div
    class="segmented slide"
    style:--i={Math.max(0, options.findIndex(([v]) => v === value))}
    style:--n={options.length}
  >
    <span class="thumb" aria-hidden="true"></span>
    {#each options as [v, label] (v)}
      <input
        class="visually-hidden"
        type="radio"
        id="{name}-{v}"
        {name}
        value={v}
        checked={value === v}
        onchange={() => set(v)}
      />
      <label for="{name}-{v}">{label}</label>
    {/each}
  </div>
{/snippet}

<Sheet title="Export" titleId="export-title" testid="export-sheet" {onclose}>
  <div class="content">
    <fieldset>
      <legend>Captions</legend>
      {@render segmented('export-captions', CAPTIONS, exp.captions, (v) =>
        editor.setExport({ captions: v as ExportSettings['captions'] }),
      )}
    </fieldset>

    <details class="more">
      <summary>More options<Icon name="chevron-down" size={18} /></summary>
      <div class="clip">
        <div class="opts">
          <div class="field">
            <label for="export-aspect">Framing</label>
            <span class="select">
              <select
                id="export-aspect"
                value={exp.aspect}
                onchange={(e) => editor.setExport({ aspect: e.currentTarget.value })}
              >
                {#each ASPECTS as [value, label] (value)}
                  <option {value}>{label}</option>
                {/each}
              </select>
              <span class="caret"><Icon name="chevron-down" size={16} /></span>
            </span>
          </div>

          {#if exp.aspect !== 'source'}
            <fieldset>
              <legend>Fill the empty space with</legend>
              {@render segmented('export-fill', FILLS, exp.fill, (v) => editor.setExport({ fill: v }))}
              {#if exp.fill === 'color'}
                <label class="colour">
                  <span>Colour</span>
                  <input
                    type="color"
                    value={exp.fill_color.toLowerCase()}
                    oninput={(e) => editor.setExport({ fill_color: e.currentTarget.value })}
                  />
                </label>
              {/if}
            </fieldset>
          {/if}

          <div class="field">
            <label for="export-size">
              <span>Caption size</span>
              <output class="tnum muted" for="export-size">{style.size.toFixed(2)}×</output>
            </label>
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

          <fieldset>
            <legend>Caption position</legend>
            {@render segmented('export-position', POSITIONS, position, setPosition)}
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
              <p class="hint muted"><span>Top</span><span>Bottom</span></p>
            {/if}
          </fieldset>

          <label class="toggle">
            <input class="visually-hidden" type="checkbox" role="switch" bind:checked={correctionsOn} />
            <span>Mark Italian mistakes (corrections)</span>
            <span class="switch" aria-hidden="true"></span>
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
            <span>Also make a WhatsApp-friendly copy (smaller, 720p)</span>
            <span class="switch" aria-hidden="true"></span>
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
      </div>
    </details>

    <p class="status" role="status" data-testid="export-notice">{notice}</p>
  </div>

  {#snippet footer()}
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    <button class="btn btn-primary btn-block render" type="button" disabled={busy} onclick={render}>
      {busy ? 'Starting…' : 'Render'}
    </button>
  {/snippet}
</Sheet>

<style>
  .content {
    display: grid;
    gap: var(--space-2);
  }
  fieldset {
    min-width: 0;
    margin: 0;
    padding: 0;
    border: 0;
  }
  legend,
  .field > label {
    display: flex;
    justify-content: space-between;
    width: 100%;
    margin-bottom: var(--space-2);
    padding: 0;
    color: var(--text-muted);
    font-size: var(--text-sm);
    font-weight: 600;
  }
  .field {
    gap: 0;
    margin: 0;
  }

  /* Segmented control with one sliding pill (the app.css .segmented paints a pill per checked
     label; here the labels stay transparent and .thumb moves instead). */
  .slide {
    position: relative;
    isolation: isolate;
  }
  .slide > input:checked + label {
    background: transparent;
    box-shadow: none;
  }
  .slide > label {
    --press-scale: 1;
  }
  .thumb {
    position: absolute;
    z-index: -1;
    top: 3px;
    bottom: 3px;
    left: 3px;
    width: calc((100% - 6px - (var(--n) - 1) * 2px) / var(--n));
    border-radius: calc(var(--radius-md) - 3px);
    background: var(--surface-3);
    box-shadow: var(--shadow-1);
    translate: calc(var(--i) * (100% + 2px)) 0;
  }
  @media (prefers-reduced-motion: no-preference) {
    .thumb {
      transition: translate var(--dur) var(--ease-out);
    }
  }
  @media (prefers-color-scheme: dark) {
    .thumb {
      /* Dark raises by lightness: the pill sits above the tonal track. */
      background: var(--fill-2); /* over the track's --fill-1: one step lighter */
      box-shadow: var(--shadow-1);
    }
  }

  /* More options: the content opens by animating its grid row 0fr → 1fr (::details-content,
     progressive enhancement; elsewhere it opens at once). */
  .more {
    margin-top: var(--space-2);
  }
  summary {
    display: flex;
    align-items: center;
    justify-content: space-between;
    min-height: var(--target);
    margin: 0 calc(-1 * var(--space-2));
    padding: 0 var(--space-2);
    border-radius: var(--radius-md);
    color: var(--text);
    font-weight: 600;
    list-style: none;
    cursor: pointer;
    --press-scale: 1;
    transition: background-color var(--dur-fast) var(--ease);
  }
  summary::-webkit-details-marker {
    display: none;
  }
  summary:active {
    background: var(--pressed);
  }
  @media (hover: hover) and (pointer: fine) {
    summary:hover {
      background: var(--hover);
    }
  }
  summary :global(.icon) {
    color: var(--text-muted);
  }
  .more[open] summary :global(.icon) {
    rotate: 180deg;
  }
  .more::details-content {
    display: grid;
    grid-template-rows: 0fr;
    transition:
      grid-template-rows var(--dur) var(--ease-out),
      content-visibility var(--dur) allow-discrete;
  }
  .more[open]::details-content {
    grid-template-rows: 1fr;
  }
  @media (prefers-reduced-motion: no-preference) {
    summary :global(.icon) {
      transition: rotate var(--dur) var(--ease-out);
    }
    .more::details-content {
      transition-duration: var(--dur-sheet);
      transition-timing-function: var(--ease-drawer);
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .more::details-content {
      transition: content-visibility var(--dur) allow-discrete;
    }
  }
  .clip {
    min-height: 0;
    overflow: clip; /* not hidden: a hidden box is a scroll container that focus can scroll */
    /* room for focus rings inside the clipping box */
    margin: 0 -4px;
    padding: 0 4px;
  }
  .opts {
    display: grid;
    gap: var(--space-5);
    padding: var(--space-2) 0 var(--space-3);
    opacity: 0;
    transition: opacity var(--dur) var(--ease-out);
  }
  .more[open] .opts {
    opacity: 1;
  }

  .select {
    position: relative;
    display: block;
  }
  select {
    width: 100%;
    height: var(--target);
    padding: 0 2.5rem 0 var(--space-3);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-md);
    background: var(--bg);
    color: var(--text);
    font: inherit;
    appearance: none; /* WebKit ignores the height of a native menulist */
  }
  .caret {
    position: absolute;
    right: var(--space-3);
    top: 50%;
    translate: 0 -50%;
    display: inline-flex;
    color: var(--text-muted);
    pointer-events: none;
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
  .colour {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    margin-top: var(--space-3);
  }
  .colour input {
    width: 4rem;
    height: var(--target);
    padding: 3px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-md);
    background: var(--bg);
    cursor: pointer;
  }

  /* Switch rows: label left, switch right (iOS settings pattern). */
  .toggle {
    position: relative;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-4);
    min-height: var(--target);
    cursor: pointer;
  }
  .switch {
    flex: none;
    position: relative;
    width: 44px;
    height: 26px;
    border-radius: var(--radius-pill);
    background: var(--fill-1);
    box-shadow: inset 0 0 0 1px var(--border-strong);
    transition:
      background-color var(--dur-fast) var(--ease),
      box-shadow var(--dur-fast) var(--ease);
  }
  .switch::after {
    content: '';
    position: absolute;
    top: 3px;
    left: 3px;
    width: 20px;
    height: 20px;
    border-radius: 50%;
    background: var(--text-muted);
    transition: background-color var(--dur-fast) var(--ease);
  }
  @media (prefers-reduced-motion: no-preference) {
    .switch::after {
      transition:
        background-color var(--dur-fast) var(--ease),
        translate var(--dur) var(--ease-out);
    }
  }
  .toggle:has(input:checked) .switch {
    background: var(--accent);
    box-shadow: inset 0 0 0 1px var(--accent);
  }
  .toggle:has(input:checked) .switch::after {
    background: var(--accent-contrast);
    translate: 18px 0;
  }
  .toggle:has(input:focus-visible) .switch {
    outline: 2px solid var(--focus);
    outline-offset: 2px;
  }
  .sub {
    display: grid;
    justify-items: start;
    gap: var(--space-2);
    margin-top: calc(-1 * var(--space-3));
  }
  .sub p {
    margin: 0;
    font-size: var(--text-sm);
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
    background: var(--stage);
  }

  .render {
    min-height: calc(var(--target) + var(--space-2));
    font-size: var(--text-md);
  }
  .error {
    margin: 0 0 var(--space-3);
    color: var(--danger);
  }
  .status {
    margin: 0;
  }
</style>
