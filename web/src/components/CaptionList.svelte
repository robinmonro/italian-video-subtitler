<script lang="ts">
  // Caption list (build step F7; docs/WEBSITE_PLAN.md §4). Rows show speaker chip, start
  // time, the IT line with correction marks and the EN line. The active row follows
  // playback until the user scrolls by hand; then "Jump to now" resumes following.
  // Tapping a row seeks there and opens the inline BlockEditor (F8/F9).
  import { tick } from 'svelte';
  import { quintOut } from 'svelte/easing';
  import { prefersReducedMotion } from 'svelte/motion';
  import { fade, fly } from 'svelte/transition';
  import type { Editor } from '../lib/editor.svelte';
  import { parseIt, renderTokens, type Segment } from '../lib/markup';
  import { fmtTime } from '../lib/overlay';
  import { initials } from '../lib/speakers';
  import type { Player } from '../lib/player.svelte';
  import BlockEditor from './BlockEditor.svelte';
  import Icon from './Icon.svelte';
  import UndoToast from './UndoToast.svelte';

  let {
    editor,
    player,
    projectId,
    selected = $bindable(null),
    onspeaker,
    beforeRetranslate,
  }: {
    editor: Editor;
    player: Player;
    projectId: string;
    selected?: string | null;
    /** Speaker chip in the block editor was tapped (it opens SpeakerPicker itself). */
    onspeaker?: (blockId: string) => void;
    beforeRetranslate?: () => Promise<unknown>;
  } = $props();

  /** User scroll gestures this recent (ms) make a scroll "manual". */
  const INTENT_MS = 500;
  const SCROLL_KEYS = new Set(['PageUp', 'PageDown', 'Home', 'End', 'ArrowUp', 'ArrowDown', ' ']);

  let list: HTMLOListElement | undefined = $state();
  let toast: ReturnType<typeof UndoToast> | undefined = $state();
  let follow = $state(true);
  /** Where "now" is relative to the viewport while not following. */
  let nowAbove = $state(false);
  /** Last user scroll gesture (wheel, touch drag, scroll key) and our last auto-scroll. */
  let intent = -Infinity;
  let autoScrolledAt = -Infinity;

  const speakerOf = (id: string | null) => editor.doc.speakers.find((s) => s.id === id);
  const speakerName = (id: string | null) => speakerOf(id)?.name || id || 'No speaker';

  /** Row (or, in a gap, the next row) to keep in view. */
  const target = $derived.by(() => {
    const i = editor.activeIndex;
    if (i >= 0) return i;
    const bs = editor.doc.blocks;
    const t = editor.currentTime;
    const n = bs.findIndex((b) => b.start > t);
    return n === -1 ? bs.length - 1 : n;
  });

  function segments(it: string): Segment[][] {
    try {
      return renderTokens(parseIt(it));
    } catch {
      return [[{ text: it, kind: 'ok' }]]; // bad markup: shown as typed (the editor explains)
    }
  }

  // ------------------------------------------------------------ follow playback

  /** Bottom edge of sticky/fixed bars (header, portrait video) covering the list. */
  function topInset(): number {
    if (!list) return 0;
    const lr = list.getBoundingClientRect();
    let inset = 0;
    for (const el of document.querySelectorAll<HTMLElement>('header, .sticky')) {
      const pos = getComputedStyle(el).position;
      if (pos !== 'sticky' && pos !== 'fixed') continue;
      const r = el.getBoundingClientRect();
      if (r.height && r.bottom > 0 && r.left < lr.right && r.right > lr.left) inset = Math.max(inset, r.bottom);
    }
    return inset;
  }

  /** Like scrollIntoView({block: 'nearest'}), but clear of the sticky video. */
  function reveal(i: number) {
    const li = list?.children[i] as HTMLElement | undefined;
    if (!li) return;
    const r = li.getBoundingClientRect();
    const top = topInset() + 8;
    const bottom = (window.visualViewport?.height ?? window.innerHeight) - 8;
    let dy = 0;
    if (r.top < top) dy = r.top - top;
    else if (r.bottom > bottom) dy = Math.min(r.bottom - bottom, r.top - top);
    if (Math.abs(dy) < 1) return;
    autoScrolledAt = performance.now();
    window.scrollBy({ top: dy, behavior: prefersReducedMotion.current ? 'auto' : 'smooth' });
  }

  $effect(() => {
    const i = target;
    if (!follow || selected !== null || i < 0) return;
    reveal(i);
  });

  function whereIsNow() {
    const li = list?.children[target] as HTMLElement | undefined;
    if (li) nowAbove = li.getBoundingClientRect().bottom < topInset();
  }

  $effect(() => {
    const mark = (e: Event) => {
      // Scrubbing (the range input or the Transport's drawn track) is not a scroll gesture.
      if (e.type === 'touchmove' && e.target instanceof Element && e.target.closest('input, [data-scrubber]')) return;
      intent = performance.now();
    };
    const key = (e: KeyboardEvent) => {
      const t = e.target;
      if (t instanceof HTMLTextAreaElement || t instanceof HTMLInputElement || t instanceof HTMLSelectElement) return;
      if (SCROLL_KEYS.has(e.key)) mark(e);
    };
    const scroll = () => {
      // Manual = a gesture came after our last auto-scroll (whose own scroll events we ignore).
      if (follow && intent > autoScrolledAt && performance.now() - intent < INTENT_MS) follow = false;
      if (!follow) whereIsNow();
    };
    const opts = { passive: true };
    window.addEventListener('wheel', mark, opts);
    window.addEventListener('touchmove', mark, opts);
    window.addEventListener('keydown', key);
    window.addEventListener('scroll', scroll, opts);
    return () => {
      window.removeEventListener('wheel', mark);
      window.removeEventListener('touchmove', mark);
      window.removeEventListener('keydown', key);
      window.removeEventListener('scroll', scroll);
    };
  });

  function jumpToNow() {
    follow = true;
    reveal(target);
  }

  // ------------------------------------------------------------ select / edit

  function pick(id: string) {
    const b = editor.doc.blocks.find((x) => x.id === id);
    if (!b) return;
    follow = true;
    selected = selected === id ? null : id;
    player.seek(b.start);
  }

  function open(id: string) {
    const b = editor.doc.blocks.find((x) => x.id === id);
    if (!b) return;
    selected = id;
    player.seek(b.start);
  }

  async function close(refocus: boolean) {
    const id = selected;
    selected = null;
    if (!refocus || !id) return;
    await tick();
    list?.querySelector<HTMLButtonElement>(`li[data-id="${CSS.escape(id)}"] .row`)?.focus();
  }

  // Undo can remove the open block (e.g. undoing an insert): close the editor.
  $effect(() => {
    if (selected !== null && !editor.doc.blocks.some((b) => b.id === selected)) selected = null;
  });

  const notify = (msg: string, undo = true) => toast?.show(msg, undo);

  // ------------------------------------------------------------ motion

  /** A duration token in ms (follows app.css, including its reduced-motion values). */
  function ms(name: string, fallback: number): number {
    const v = parseFloat(getComputedStyle(document.documentElement).getPropertyValue(name));
    return Number.isFinite(v) ? v : fallback;
  }

  // Rows only move on structural edits (split, merge, delete, insert and their undo/redo), which
  // change the block count. Playback, follow scrolling and text/timing edits never animate rows.
  let count = -1;
  let structuralUntil = -Infinity;
  $effect.pre(() => {
    const n = editor.doc.blocks.length;
    if (count >= 0 && n !== count) structuralUntil = performance.now() + 100;
    count = n;
  });
  const structural = () => performance.now() < structuralUntil;

  /** FLIP, translate only: svelte/animate's flip also scales rows whose height changed (e.g. the
   *  open block after a merge), which squashes the text and its controls mid-animation. */
  function move(_node: Element, { from, to }: { from: DOMRect; to: DOMRect }) {
    const dx = from.left - to.left;
    const dy = from.top - to.top;
    if (!structural() || prefersReducedMotion.current || (!dx && !dy)) return { duration: 0 };
    return {
      duration: ms('--dur', 200),
      easing: quintOut,
      css: (_t: number, u: number) => `transform: translate(${u * dx}px, ${u * dy}px)`,
    };
  }

  function enter(node: Element) {
    if (!structural()) return { duration: 0 };
    return fade(node, { duration: ms('--dur', 200) });
  }
</script>

{#snippet mark(s: Segment)}
  {#if s.kind === 'added'}<ins class="mk added">{s.text}</ins
    >{:else if s.kind === 'extra'}<del class="mk extra">{s.text}</del
    >{:else if s.kind === 'wrong'}<del class="mk wrong">{s.text}</del><ins class="mk fix">{s.fix}</ins
    >{:else}{s.text}{/if}
{/snippet}

<ol class="blocks" data-testid="caption-list" bind:this={list}>
  {#each editor.doc.blocks as b, i (b.id)}
    <li
      class={['block', { active: i === editor.activeIndex, open: selected === b.id }]}
      data-id={b.id}
      aria-current={i === editor.activeIndex ? 'true' : undefined}
      animate:move
      in:enter
    >
      {#if selected === b.id}
        <BlockEditor
          {editor}
          block={b}
          {projectId}
          onclose={close}
          onselect={open}
          {notify}
          {onspeaker}
          {beforeRetranslate}
          seek={(t) => player.seek(t)}
        />
      {:else}
        <button class="row" type="button" onclick={() => pick(b.id)}>
          <span
            class={['chip', { two: Array.from(initials(speakerOf(b.speaker))).length > 1 }]}
            style:--spk={speakerOf(b.speaker)?.color ?? 'var(--text-muted)'}
            aria-hidden="true">{initials(speakerOf(b.speaker))}</span
          >
          <span class="visually-hidden">{speakerName(b.speaker)},</span>
          <span class="when tnum">{fmtTime(b.start)}</span>
          <span class="text">
            <span class="it" lang="it">{#each segments(b.it) as word, w (w)}{w ? ' ' : ''}{#each word as s, k (k)}{@render mark(s)}{/each}{/each}</span>
            {#if b.en.trim()}
              <span class="en muted" lang="en">{b.en}</span>
            {:else}
              <span class="en empty">No translation</span>
            {/if}
          </span>
        </button>
      {/if}
    </li>
  {/each}
</ol>

{#if !follow && selected === null && editor.doc.blocks.length}
  <button
    class="btn jump"
    type="button"
    onclick={jumpToNow}
    in:fly={{ y: prefersReducedMotion.current ? 0 : 8, duration: ms('--dur', 200), easing: quintOut }}
    out:fade={{ duration: ms('--dur-fast', 120) }}
  >
    Jump to now <Icon name={nowAbove ? 'chevron-up' : 'chevron-down'} size={18} />
  </button>
{/if}

<UndoToast bind:this={toast} {editor} />

<style>
  /* Rows are quiet text: no dividers, spacing does the grouping. The active row (under the
     playhead) is tinted and its speaker chip ringed; no side stripe. */
  .blocks {
    display: grid;
    gap: 2px;
    list-style: none;
    padding: 0;
    margin: 0 0 var(--space-4);
  }
  .block {
    border-radius: var(--radius-md);
    transition: background-color var(--dur-fast) var(--ease);
  }
  .block.active {
    background: var(--accent-soft);
  }
  .block.open {
    background: none; /* the block editor brings its own surface */
  }
  .row {
    --press-scale: 1; /* tapped constantly: no press scale (FRONTEND_GUIDE §2) */
    display: flex;
    gap: var(--space-2);
    align-items: flex-start;
    width: 100%;
    min-height: var(--target);
    padding: var(--space-3);
    border: 0;
    border-radius: inherit;
    background: none;
    color: inherit;
    font: inherit;
    text-align: left;
    cursor: pointer;
    transition: background-color var(--dur-fast) var(--ease);
  }
  .row:active {
    background: var(--pressed);
  }
  @media (hover: hover) and (pointer: fine) {
    .row:hover {
      background: var(--hover);
    }
    .row:active {
      background: var(--pressed);
    }
  }
  .chip {
    flex: none;
    display: inline-grid;
    place-items: center;
    width: 30px; /* fits two initials ("NM") */
    height: 30px;
    border-radius: var(--radius-pill);
    background: var(--spk);
    color: var(--on-speaker);
    font-weight: 700;
    font-size: var(--text-sm);
    line-height: 1;
    white-space: nowrap;
  }
  .chip.two {
    font-size: var(--text-xs); /* two initials ("NM") fit the same circle */
    letter-spacing: -0.02em;
  }
  .active .chip {
    /* 2 px gap in the row tint, then a 2 px ring in the speaker's colour. */
    box-shadow:
      0 0 0 2px var(--accent-soft),
      0 0 0 4px var(--spk);
  }
  .when {
    flex: none;
    margin-left: var(--space-1); /* chip → time a touch wider than time → text */
    padding-top: 0.15em;
    color: var(--text-muted);
    font-size: var(--text-sm);
  }
  .active .when {
    color: var(--accent);
    font-weight: 500;
  }
  .text {
    display: grid;
    gap: 2px;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .en {
    font-size: var(--text-sm);
  }
  .empty {
    color: var(--text-muted); /* ≥ 4.5:1 on the active tint too (--text-subtle isn't) */
    font-style: italic; /* reads as a status, not as a translation */
  }
  .mk {
    text-decoration-thickness: 2px;
  }
  .added,
  .fix {
    color: var(--ok);
    text-decoration: none;
    font-weight: 600;
  }
  .added {
    text-decoration: underline;
  }
  .fix {
    font-size: 0.8em;
    vertical-align: 0.5em;
    margin-left: 0.1em;
  }
  .extra,
  .wrong {
    color: var(--danger);
    text-decoration: line-through;
  }
  /* Floating pill above the bottom safe area (and clear of the undo toast's slot). */
  .jump {
    position: fixed;
    z-index: 15;
    inset-inline: 0;
    bottom: calc(max(var(--space-4), env(safe-area-inset-bottom)) + var(--target) + var(--space-3));
    width: max-content;
    margin-inline: auto;
    gap: var(--space-1);
    padding: 0 var(--space-3) 0 var(--space-4);
    border-radius: var(--radius-pill);
    font-size: var(--text-sm);
    --pill: var(--surface-3); /* opaque: it floats over caption text */
    background: var(--pill);
    box-shadow: var(--shadow-2);
  }
  .jump:active {
    background: linear-gradient(var(--pressed), var(--pressed)) var(--pill);
  }
  @media (hover: hover) and (pointer: fine) {
    .jump:hover {
      background: linear-gradient(var(--hover), var(--hover)) var(--pill);
    }
    .jump:active {
      background: linear-gradient(var(--pressed), var(--pressed)) var(--pill);
    }
  }
  @media (prefers-color-scheme: dark) {
    /* Shadows barely read on dark: lift the pill by lightness plus a faint top highlight. */
    .jump {
      --pill: var(--surface-2);
      box-shadow:
        inset 0 1px 0 var(--fill-1),
        var(--shadow-2);
    }
    /* Speaker colours are dark (they match the burned outlines): lift the ring to read on dark. */
    .active .chip {
      box-shadow:
        0 0 0 2px var(--accent-soft),
        0 0 0 4px color-mix(in oklab, var(--spk) 55%, var(--text));
    }
  }
  @media (min-width: 768px) {
    .jump {
      inset-inline: auto var(--space-5);
      margin: 0;
    }
  }
</style>
