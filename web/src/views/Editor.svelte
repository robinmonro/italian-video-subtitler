<script lang="ts">
  // Editor shell (#/v/:id): loads the caption doc, then video + transport (sticky) and the
  // caption list. Lazily loaded by App.svelte (own chunk).
  import { untrack } from 'svelte';
  import { MediaQuery } from 'svelte/reactivity';
  import { api } from '../lib/api';
  import { Autosave } from '../lib/autosave.svelte';
  import { Editor, type CaptionDoc } from '../lib/editor.svelte';
  import { Player } from '../lib/player.svelte';
  import CaptionList from '../components/CaptionList.svelte';
  import HistoryButtons from '../components/HistoryButtons.svelte';
  import Icon from '../components/Icon.svelte';
  import ConflictDialog from '../components/ConflictDialog.svelte';
  import SaveStatus from '../components/SaveStatus.svelte';
  import ExportSheet from '../components/ExportSheet.svelte';
  import SpeakersSheet from '../components/SpeakersSheet.svelte';
  import Transport from '../components/Transport.svelte';
  import VideoPane from '../components/VideoPane.svelte';
  import ShortcutsDialog from '../components/ShortcutsDialog.svelte';
  import { SEEK_STEP, shortcutFor } from '../lib/shortcuts';
  import { titleOf, type Project } from '../lib/projects';
  import { docTitle } from '../lib/router.svelte';

  let { id }: { id: string } = $props();

  const editor = new Editor();
  const player = new Player(editor);
  const autosave = new Autosave(editor, untrack(() => id)); // App.svelte keys this view by id
  let status: 'loading' | 'ready' | 'error' = $state('loading');
  let error = $state('');
  let selected: string | null = $state(null);
  let exportOpen = $state(false);
  let exportBtn: HTMLButtonElement | undefined = $state();
  let speakersOpen = $state(false);
  let speakersBtn: HTMLButtonElement | undefined = $state();
  let helpOpen = $state(false);
  /** Where focus goes back to when the shortcuts dialog closes. */
  let helpReturn: HTMLElement | null = null;
  /** Height of the sticky video block (portrait): focused items scroll clear of it. */
  let topH = $state(0);
  /** Height of the sticky editor toolbar (all widths). */
  let barH = $state(0);
  /** Two columns (video beside the list): only the toolbar covers the list. */
  const wide = new MediaQuery('min-width: 768px');
  /** Clip title for the toolbar; null until known (or if the project can't be read). */
  let title: string | null = $state(null);

  async function load() {
    status = 'loading';
    try {
      const doc = await api.get<CaptionDoc>(`/projects/${encodeURIComponent(id)}/captions`);
      editor.load(doc);
      autosave.restore(doc); // a newer copy saved on this phone wins (or asks)
      status = 'ready';
    } catch {
      // Not the server's code: it means nothing to the user.
      error = 'Couldn’t load the captions. Try again.';
      status = 'error';
    }
  }
  void load();
  api.get<Project>(`/projects/${encodeURIComponent(untrack(() => id))}`).then(
    (p) => (title = titleOf(p)),
    () => {}, // the title is a nicety: the editor works without it
  );
  // "Editing clip.mp4 · Italian Subtitler" (the router set "Editor").
  $effect(() => {
    if (title) document.title = docTitle(`Editing ${title}`);
  });

  // Autosave (F11): debounce after each edit; save at once when a field loses focus.
  $effect(() => {
    void editor.revision;
    untrack(() => autosave.changed());
  });
  $effect(() => autosave.attach());
  function onfocusout(e: FocusEvent) {
    const t = e.target as HTMLElement | null;
    if (t?.matches('textarea, input')) void autosave.flush();
    if (tip && tipTarget(t)) hideTip();
  }

  // WCAG 2.4.11: scroll-padding-top keeps focus out from under the sticky bars. --sticky-h is
  // everything sticky below the global header: toolbar + video in portrait, the toolbar alone at
  // ≥ 768 px (the video sits beside the list). app.css's html rule turns it into scroll-padding-top.
  $effect(() => {
    const s = document.documentElement.style;
    s.setProperty('--sticky-h', `${barH + (wide.current ? 0 : topH)}px`);
    return () => {
      s.removeProperty('--sticky-h');
    };
  });

  // Toolbar tooltips (pointer hover or keyboard focus) for elements with data-tip, plus the
  // shortcut from data-kbd ("⌘ Shift Z" → one <kbd> per key). The first one waits 400 ms; while
  // one is showing, or just after, the next appears at once (no fade).
  type Tip = { el: Element; text: string; keys: string[]; x: number; y: number; warm: boolean };
  let tip: Tip | null = $state(null);
  let tipTimer: ReturnType<typeof setTimeout> | undefined;
  let tipPending: Element | null = null;
  let tipHiddenAt = -Infinity;
  function showTip(el: HTMLElement) {
    const text = el.dataset.tip;
    if (!text || tip?.el === el || tipPending === el) return;
    clearTimeout(tipTimer);
    tipPending = el;
    const warm = tip !== null || performance.now() - tipHiddenAt < 500;
    const place = () => {
      tipPending = null;
      if (!el.isConnected) return;
      const r = el.getBoundingClientRect();
      const keys = el.dataset.kbd ? el.dataset.kbd.split(' ') : [];
      tip = { el, text, keys, x: r.left + r.width / 2, y: r.bottom + 6, warm };
    };
    if (warm) place();
    else tipTimer = setTimeout(place, 400);
  }
  function hideTip() {
    clearTimeout(tipTimer);
    tipPending = null;
    if (tip) tipHiddenAt = performance.now();
    tip = null;
  }
  const tipTarget = (t: EventTarget | null) =>
    t instanceof Element ? t.closest<HTMLElement>('.ebar [data-tip]') : null;
  function onpointerover(e: PointerEvent) {
    if (e.pointerType !== 'mouse') return;
    const el = tipTarget(e.target);
    if (el) showTip(el);
  }
  function onpointerout(e: PointerEvent) {
    const el = tipTarget(e.target);
    if (el && !el.contains(e.relatedTarget as Node | null)) hideTip();
  }
  function onfocusin(e: FocusEvent) {
    const el = tipTarget(e.target);
    if (el?.matches(':focus-visible')) showTip(el);
    else if (tip) hideTip();
  }

  // Desktop shortcuts (F14; lib/shortcuts.ts). Block actions (split, merge, set start/end)
  // are handled by the open BlockEditor.
  function onkeydown(e: KeyboardEvent) {
    if (e.key === 'Escape' && tip) hideTip();
    if (status !== 'ready') return;
    switch (shortcutFor(e)) {
      case 'toggle':
        player.toggle();
        break;
      case 'back':
        player.seek(editor.currentTime - SEEK_STEP);
        break;
      case 'forward':
        player.seek(editor.currentTime + SEEK_STEP);
        break;
      case 'undo':
        editor.undo();
        break;
      case 'redo':
        editor.redo();
        break;
      case 'help':
        openHelp();
        break;
      default:
        return;
    }
    e.preventDefault();
  }
  function openHelp() {
    helpReturn = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    helpOpen = true;
  }

  const base = $derived(`/api/projects/${encodeURIComponent(id)}`);
</script>

<svelte:window {onkeydown} onscroll={hideTip} />

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<main
  class="page editor"
  style:--ebar-h={`${barH}px`}
  {onfocusin}
  {onfocusout}
  {onpointerover}
  {onpointerout}
  onpointerdown={hideTip}
>
  <header class="ebar" bind:offsetHeight={barH}>
    <a class="btn btn-ghost btn-sm back" href="#/videos" aria-label="Back to videos">
      <Icon name="chevron-left" /><span class="lbl">Videos</span>
    </a>
    <h1 class={['title', { known: title !== null }]}>{title ?? 'Edit captions'}</h1>
    <SaveStatus {autosave} />
    <div class="end">
      <HistoryButtons {editor} />
      <button
        class="btn btn-ghost btn-icon btn-sm keys-btn"
        type="button"
        aria-label="Keyboard shortcuts"
        aria-haspopup="dialog"
        aria-keyshortcuts="?"
        data-tip="Keyboard shortcuts"
        data-kbd="?"
        onclick={openHelp}
      >
        <Icon name="keyboard" />
      </button>
      <button
        class="btn btn-ghost btn-sm speakers"
        type="button"
        aria-haspopup="dialog"
        bind:this={speakersBtn}
        disabled={status !== 'ready'}
        onclick={() => (speakersOpen = true)}><Icon name="speakers" /><span class="lbl">Speakers</span></button
      >
      <button
        class="btn btn-primary btn-sm export"
        type="button"
        aria-haspopup="dialog"
        bind:this={exportBtn}
        disabled={status !== 'ready'}
        onclick={() => (exportOpen = true)}>Export</button
      >
    </div>
  </header>
  <SaveStatus {autosave} banner />
  <div class="split">
    <section class="sticky top" aria-label="Video" bind:offsetHeight={topH}>
      <VideoPane
        {editor}
        {player}
        src={`${base}/proxy.mp4`}
        poster={`${base}/poster.jpg`}
        compact={selected !== null}
      />
      <Transport {player} />
    </section>
    <section aria-label="Captions">
      {#if status === 'loading'}
        <p class="muted" aria-busy="true">Loading captions…</p>
      {:else if status === 'error'}
        <div role="alert">
          <p>{error}</p>
          <button class="btn" type="button" onclick={load}>Retry</button>
        </div>
      {:else}
        <CaptionList {editor} {player} projectId={id} bind:selected beforeRetranslate={() => autosave.flush()} />
      {/if}
    </section>
  </div>
  {#if tip}
    <div class={['tip', { warm: tip.warm }]} aria-hidden="true" style:left={`${tip.x}px`} style:top={`${tip.y}px`}>
      {tip.text}{#each tip.keys as k, i (i)}<kbd>{k}</kbd>{/each}
    </div>
  {/if}
</main>

<ConflictDialog {autosave} />

{#if speakersOpen}
  <SpeakersSheet
    {editor}
    onclose={() => {
      speakersOpen = false;
      speakersBtn?.focus();
    }}
  />
{/if}

{#if helpOpen}
  <ShortcutsDialog
    onclose={() => {
      helpOpen = false;
      if (helpReturn?.isConnected) helpReturn.focus();
      helpReturn = null;
    }}
  />
{/if}

{#if exportOpen}
  <ExportSheet
    {id}
    {editor}
    flush={async () => {
      await autosave.flush();
      return !autosave.pending;
    }}
    onclose={() => {
      exportOpen = false;
      exportBtn?.focus();
    }}
  />
{/if}

<style>
  .editor {
    padding-top: 0; /* the toolbar sits right under the global header */
  }

  /* Editor toolbar: sticky under the global header at every width. Phone: back, status,
     undo/redo, Speakers (icon) and Export fit 390 px; the title shows from 480 px. */
  .ebar {
    position: sticky;
    top: var(--header-h);
    z-index: 6;
    display: flex;
    align-items: center;
    gap: var(--space-1);
    margin-bottom: var(--space-1); /* phone: every px of sticky height counts */
    background: var(--bg);
  }
  .back {
    flex: none;
    gap: var(--space-1);
    padding-inline: var(--space-1) var(--space-3);
    margin-left: calc(-1 * var(--space-2)); /* the icon, not the button edge, lines up with the content */
    color: var(--text-muted);
  }
  .title {
    min-width: 0;
    margin: 0 var(--space-2) 0 0;
    font-family: var(--font-ui);
    font-size: var(--text-md);
    font-weight: 600;
    letter-spacing: normal;
    line-height: var(--leading-tight);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  /* No known title, or a narrow phone: the heading is for screen readers only. */
  .title:not(.known) {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }
  @media (max-width: 479.98px) {
    .title {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
    }
  }
  .end {
    display: flex;
    align-items: center;
    gap: var(--space-1);
    margin-left: auto;
    flex: none;
  }
  .speakers {
    gap: var(--space-2);
  }
  .export {
    margin-left: var(--space-1);
  }
  .keys-btn {
    display: none; /* phones and tablets in portrait: no hardware keyboard expected */
  }
  /* Phone: icon-only back and Speakers (the label stays as the accessible name). */
  @media (max-width: 767.98px) {
    .back,
    .speakers {
      width: var(--target);
      padding: 0;
      justify-content: center;
    }
    .back .lbl,
    .speakers .lbl {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }
    .export {
      padding-inline: var(--space-4);
    }
  }
  @media (min-width: 768px) {
    .ebar {
      gap: var(--space-2);
      padding-block: var(--space-2);
      margin-bottom: var(--space-3);
    }
    .keys-btn {
      display: inline-flex;
      margin-left: var(--space-2);
    }
    .export {
      margin-left: var(--space-2);
    }
  }

  /* Portrait: video + transport stick under the toolbar; the list scrolls beneath. */
  @media (max-width: 767.98px) {
    .top {
      position: sticky;
      top: calc(var(--header-h) + var(--ebar-h, 0px));
      z-index: 5;
      background: var(--bg);
    }
  }
  /* Desktop: the video column sticks beside the list (sized to fit the window by VideoPane);
     it scrolls on its own only if the window is too short for even the minimum stage. */
  @media (min-width: 768px) {
    .top {
      max-height: calc(100dvh - var(--header-h) - var(--ebar-h, 0px) - var(--space-4));
      overflow-y: auto;
      overscroll-behavior: contain;
      padding: 4px; /* room for focus outlines inside the scroller */
      margin: -4px;
    }
  }

  /* Tooltip: a label + shortcut chips under the hovered/focused toolbar control. */
  .tip {
    position: fixed;
    z-index: 30;
    translate: -50% 0;
    display: flex;
    align-items: center;
    gap: var(--space-1);
    padding: var(--space-1) var(--space-2);
    border-radius: var(--radius-sm);
    background: var(--surface-3);
    box-shadow: var(--shadow-2);
    color: var(--text);
    font-size: var(--text-xs);
    font-weight: 500;
    line-height: 1.6;
    white-space: nowrap;
    pointer-events: none;
    transition: opacity var(--dur-pop) var(--ease-out);
  }
  .tip kbd:first-of-type {
    margin-left: var(--space-1);
  }
  @starting-style {
    .tip {
      opacity: 0;
    }
  }
  .tip.warm {
    transition: none;
  }
</style>
