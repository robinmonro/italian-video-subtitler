<script lang="ts" module>
  // Fine-timing waveform (build step F12; docs/WEBSITE_PLAN.md §4 "▸ Fine timing").
  // Hidden in a <details> (open by default at ≥ 1200 px, then remembered while the page
  // lives). A canvas shows peaks.json for the block ± 2 s (zoom: −/+ or pinch / ctrl+wheel);
  // the block is shaded, neighbours faint, plus a playhead. The start/end handles are
  // sliders: a drag snaps its offset to 0.05 s and goes through Editor.setStart/setEnd
  // (same clamping as the ±0.1 s buttons) as one undo entry; arrows ±0.1 s, shift ±0.5 s.
  // Tapping the waveform seeks. Only the handles have touch-action:none, so swiping the
  // waveform still scrolls the page.
  import { api, ApiError } from '../lib/api';

  export interface Peaks {
    rate: number;
    peaks: number[];
  }

  /** One fetch per project; null = unavailable (missing, or no audio). */
  const cache = new Map<string, Promise<Peaks | null>>();

  export function loadPeaks(projectId: string): Promise<Peaks | null> {
    let p = cache.get(projectId);
    if (!p) {
      p = api.get<Peaks>(`/projects/${encodeURIComponent(projectId)}/peaks.json`).then(
        (r) => (r && r.rate > 0 && Array.isArray(r.peaks) && r.peaks.length ? r : null),
        (e) => {
          if (!(e instanceof ApiError && e.status >= 400)) cache.delete(projectId); // network: retry later
          return null;
        },
      );
      cache.set(projectId, p);
    }
    return p;
  }

  let rememberedOpen: boolean | null = null;
  let drags = 0;
</script>

<script lang="ts">
  import { prefersReducedMotion } from 'svelte/motion';
  import { quintOut } from 'svelte/easing';
  import { MIN_DUR, type Block, type Edge, type Editor } from '../lib/editor.svelte';
  import { fmtTime } from '../lib/overlay';
  import Icon from './Icon.svelte';

  let {
    editor,
    block,
    projectId,
    seek,
  }: {
    editor: Editor;
    block: Block;
    projectId: string;
    seek?: (t: number) => void;
  } = $props();

  /** Seconds shown either side of the block at zoom 1. */
  const PAD = 2;
  /** Drag offsets snap to this. */
  const SNAP = 0.05;
  const MIN_ZOOM = 0.5;
  const MAX_ZOOM = 16;
  /** A pointer that moves less than this (px) is a tap. */
  const TAP_PX = 8;

  const startOpen = rememberedOpen ?? (typeof matchMedia === 'function' && matchMedia('(min-width: 1200px)').matches);
  let open = $state(startOpen);
  $effect(() => {
    rememberedOpen = open;
  });

  // Disclosure motion: the summary toggles `open` itself so closing can animate before the
  // <details> hides its content; `shown` drives the body. Opened from outside (e.g. tests
  // setting .open), the body just appears.
  let shown = $state(startOpen);
  $effect(() => {
    shown = open;
  });
  function toggle(e: MouseEvent) {
    e.preventDefault();
    if (!open) {
      open = true;
      shown = true;
    } else if (shown) shown = false; // outroend closes the details
  }

  /** A motion token in ms (app.css; reduced motion shortens them there). */
  function ms(name: string, fallback: number): number {
    const v = parseFloat(getComputedStyle(document.documentElement).getPropertyValue(name));
    return Number.isFinite(v) ? v : fallback;
  }
  /** Height reveal with a fade; exits faster; reduced motion = fade only. */
  function reveal(node: HTMLElement, { out = false }: { out?: boolean } = {}) {
    const h = node.offsetHeight;
    const still = prefersReducedMotion.current;
    return {
      duration: ms(out ? '--dur-fast' : '--dur', out ? 120 : 200),
      easing: quintOut,
      css: (t: number) => (still ? `opacity: ${t}` : `height: ${t * h}px; opacity: ${t}; overflow: clip`),
    };
  }

  let peaks: Peaks | null = $state(null);
  let status: 'loading' | 'ready' | 'missing' = $state('loading');
  $effect(() => {
    if (!open || status === 'ready') return;
    let live = true;
    loadPeaks(projectId).then((p) => {
      if (!live) return;
      peaks = p;
      status = p ? 'ready' : 'missing';
    });
    return () => {
      live = false;
    };
  });

  let zoom = $state(1);
  /** Edge to keep in view when the block is wider than the zoomed window. */
  let focusEdge: Edge = $state('start');
  /** View frozen while a handle is dragged, so pixels keep their meaning. */
  let frozen: { t0: number; span: number } | null = $state(null);

  const id = $derived(block.id);
  const index = $derived(editor.doc.blocks.findIndex((b) => b.id === block.id));
  const prev = $derived(index > 0 ? editor.doc.blocks[index - 1] : undefined);
  const next = $derived(editor.doc.blocks[index + 1]);
  const durationKnown = $derived(Number.isFinite(editor.duration) && editor.duration > 0);

  const view = $derived.by(() => {
    if (frozen) return frozen;
    const len = block.end - block.start;
    const span = (len + 2 * PAD) / zoom;
    let center = (block.start + block.end) / 2;
    if (len + 0.4 > span) center = focusEdge === 'start' ? block.start + span / 2 - 0.2 : block.end - span / 2 + 0.2;
    let t0 = center - span / 2;
    if (durationKnown) t0 = Math.min(t0, editor.duration - span);
    return { t0: Math.max(0, t0), span };
  });

  const pct = (t: number) => ((t - view.t0) / view.span) * 100;
  const clampPct = (p: number) => Math.min(100, Math.max(0, p));

  const startMin = $derived(prev ? prev.end : 0);
  const startMax = $derived(Math.round((block.end - MIN_DUR) * 1000) / 1000);
  const endMin = $derived(Math.round((block.start + MIN_DUR) * 1000) / 1000);
  const endMax = $derived(Math.min(next ? next.start : Infinity, durationKnown ? editor.duration : Infinity));

  // ------------------------------------------------------------ canvas

  let canvas: HTMLCanvasElement | undefined = $state();
  let width = $state(0);
  let height = $state(0);
  let dpr = $state(1);

  function measure(node: HTMLElement) {
    const ro = new ResizeObserver(() => {
      width = node.clientWidth;
      height = node.clientHeight;
      dpr = window.devicePixelRatio || 1;
    });
    ro.observe(node);
    return () => ro.disconnect();
  }

  $effect(() => {
    const c = canvas;
    if (!c || !width || !height) return;
    const W = Math.round(width * dpr);
    const H = Math.round(height * dpr);
    if (c.width !== W) c.width = W;
    if (c.height !== H) c.height = H;
    const g = c.getContext('2d');
    if (!g) return;
    const css = getComputedStyle(c);
    const accent = css.getPropertyValue('--accent').trim() || '#142d78';
    const ink = css.getPropertyValue('--text').trim() || '#16161a';
    const muted = css.getPropertyValue('--text-muted').trim() || '#5b5b66';
    const { t0, span } = view;
    const x = (t: number) => ((t - t0) / span) * W;
    g.clearRect(0, 0, W, H);

    // Neighbouring captions, faint (the open block's selection is the .sel element).
    for (const b of editor.doc.blocks) {
      if (b.id === id || b.end < t0 || b.start > t0 + span) continue;
      g.globalAlpha = 0.06;
      g.fillStyle = ink;
      g.fillRect(x(b.start), 0, x(b.end) - x(b.start), H);
    }

    const p = peaks;
    if (p) {
      const step = Math.max(1, Math.round(dpr * 2));
      const mid = H / 2;
      for (let px = 0; px < W; px += step) {
        const ta = t0 + (px / W) * span;
        const tb = t0 + ((px + step) / W) * span;
        const ia = Math.max(0, Math.floor(ta * p.rate));
        const ib = Math.min(p.peaks.length, Math.max(ia + 1, Math.ceil(tb * p.rate)));
        let v = 0;
        for (let i = ia; i < ib; i++) if (p.peaks[i] > v) v = p.peaks[i];
        if (!v) continue;
        const h = Math.max(dpr, (v / 255) * (H - 4 * dpr));
        const inside = ta >= block.start && ta < block.end;
        g.globalAlpha = inside ? 0.85 : 0.4;
        g.fillStyle = inside ? accent : muted;
        g.fillRect(px, mid - h / 2, Math.max(1, step - dpr / 2), h);
      }
    }
    g.globalAlpha = 1;
  });

  // ------------------------------------------------------------ zoom

  function setZoom(z: number) {
    zoom = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, z));
  }

  function wheel(node: HTMLElement) {
    const on = (e: WheelEvent) => {
      if (!e.ctrlKey) return; // trackpad pinch
      e.preventDefault();
      setZoom(zoom * Math.exp(-e.deltaY / 200));
    };
    node.addEventListener('wheel', on, { passive: false });
    return () => node.removeEventListener('wheel', on);
  }

  // ------------------------------------------------------------ tap to seek, pinch

  const touches = new Map<number, { x: number; y: number; x0: number; y0: number }>();
  let pinch: { d0: number; z0: number } | null = null;

  const dist = () => {
    const [a, b] = [...touches.values()];
    return Math.hypot(a.x - b.x, a.y - b.y);
  };

  function down(e: PointerEvent) {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    touches.set(e.pointerId, { x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY });
    if (touches.size === 2) pinch = { d0: dist() || 1, z0: zoom };
  }
  function move(e: PointerEvent) {
    const p = touches.get(e.pointerId);
    if (!p) return;
    p.x = e.clientX;
    p.y = e.clientY;
    if (pinch && touches.size === 2) setZoom((pinch.z0 * dist()) / pinch.d0);
  }
  function up(e: PointerEvent) {
    const p = touches.get(e.pointerId);
    touches.delete(e.pointerId);
    if (!p) return;
    if (pinch) {
      if (!touches.size) pinch = null;
      return;
    }
    if (Math.abs(p.x - p.x0) > TAP_PX || Math.abs(p.y - p.y0) > TAP_PX || !canvas) return;
    const r = canvas.getBoundingClientRect();
    seek?.(view.t0 + ((e.clientX - r.left) / r.width) * view.span);
  }
  function cancel(e: PointerEvent) {
    touches.delete(e.pointerId);
    if (!touches.size) pinch = null;
  }

  // ------------------------------------------------------------ handles

  let drag: { edge: Edge; pointer: number; x0: number; v0: number; group: string } | null = null;

  function apply(edge: Edge, t: number, group?: string) {
    if (edge === 'start') editor.setStart(id, t, group);
    else editor.setEnd(id, t, group);
  }

  function handleDown(edge: Edge) {
    return (e: PointerEvent & { currentTarget: HTMLElement }) => {
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      e.preventDefault();
      e.currentTarget.focus({ preventScroll: true });
      e.currentTarget.setPointerCapture?.(e.pointerId);
      focusEdge = edge;
      frozen = { ...view };
      drag = { edge, pointer: e.pointerId, x0: e.clientX, v0: block[edge], group: `wave${++drags}` };
    };
  }
  function handleMove(e: PointerEvent) {
    const d = drag;
    if (!d || d.pointer !== e.pointerId || !frozen || !width) return;
    const dt = ((e.clientX - d.x0) / width) * frozen.span;
    apply(d.edge, d.v0 + Math.round(dt / SNAP) * SNAP, d.group);
  }
  function handleUp(e: PointerEvent) {
    if (!drag || drag.pointer !== e.pointerId) return;
    drag = null;
    frozen = null;
  }

  function handleKey(edge: Edge) {
    return (e: KeyboardEvent) => {
      const step = e.shiftKey ? 0.5 : 0.1;
      const d =
        e.key === 'ArrowRight' || e.key === 'ArrowUp' ? step
        : e.key === 'ArrowLeft' || e.key === 'ArrowDown' ? -step
        : e.key === 'PageUp' ? 0.5
        : e.key === 'PageDown' ? -0.5
        : 0;
      if (!d) return;
      e.preventDefault();
      focusEdge = edge;
      editor.nudge(id, edge, d);
    };
  }

  const rnd = (t: number) => Math.round(t * 1000) / 1000;
</script>

<details class="fine" bind:open data-testid="fine-timing">
  <summary class={['btn btn-ghost btn-sm', { on: shown }]} onclick={toggle}
    ><span class="disc"><Icon name="chevron-right" size={18} /></span>Fine timing</summary
  >
  {#if shown}
    <div class="body" in:reveal out:reveal={{ out: true }} onoutroend={() => (open = false)}>
      <div class="zoom">
        <span class="hint">Drag the edges, or tap to seek</span>
        <div class="zoom-btns">
          <button
            class="btn btn-ghost btn-sm btn-icon"
            type="button"
            aria-label="Zoom out"
            disabled={zoom <= MIN_ZOOM}
            onclick={() => setZoom(zoom / 1.5)}><Icon name="minus" size={18} /></button
          >
          <button
            class="btn btn-ghost btn-sm btn-icon"
            type="button"
            aria-label="Zoom in"
            disabled={zoom >= MAX_ZOOM}
            onclick={() => setZoom(zoom * 1.5)}><Icon name="plus" size={18} /></button
          >
        </div>
      </div>
      <div
        class="wave"
        data-testid="waveform"
        data-t0={view.t0}
        data-span={view.span}
        {@attach measure}
        {@attach wheel}
      >
        <div
          class="sel"
          aria-hidden="true"
          style:left="{clampPct(pct(block.start))}%"
          style:right="{100 - clampPct(pct(block.end))}%"
        ></div>
        <canvas
          bind:this={canvas}
          aria-hidden="true"
          onpointerdown={down}
          onpointermove={move}
          onpointerup={up}
          onpointercancel={cancel}
        ></canvas>
        {#if status === 'missing'}
          <p class="na muted">Waveform unavailable</p>
        {/if}
        <div
          class={['playhead', { off: pct(editor.currentTime) < 0 || pct(editor.currentTime) > 100 }]}
          aria-hidden="true"
          style:left="{clampPct(pct(editor.currentTime))}%"
        ></div>
        <div
          class="handle start"
          role="slider"
          tabindex="0"
          aria-label="Start time"
          aria-orientation="horizontal"
          aria-valuemin={rnd(startMin)}
          aria-valuemax={rnd(startMax)}
          aria-valuenow={block.start}
          aria-valuetext={fmtTime(block.start)}
          style:left="{clampPct(pct(block.start))}%"
          onpointerdown={handleDown('start')}
          onpointermove={handleMove}
          onpointerup={handleUp}
          onpointercancel={handleUp}
          onlostpointercapture={handleUp}
          onfocus={() => (focusEdge = 'start')}
          onkeydown={handleKey('start')}
        ></div>
        <div
          class="handle end"
          role="slider"
          tabindex="0"
          aria-label="End time"
          aria-orientation="horizontal"
          aria-valuemin={rnd(endMin)}
          aria-valuemax={Number.isFinite(endMax) ? rnd(endMax) : undefined}
          aria-valuenow={block.end}
          aria-valuetext={fmtTime(block.end)}
          style:left="{clampPct(pct(block.end))}%"
          onpointerdown={handleDown('end')}
          onpointermove={handleMove}
          onpointerup={handleUp}
          onpointercancel={handleUp}
          onlostpointercapture={handleUp}
          onfocus={() => (focusEdge = 'end')}
          onkeydown={handleKey('end')}
        ></div>
      </div>
    </div>
  {/if}
</details>

<style>
  /* Disclosure row: quiet, left-aligned; the chevron turns as it opens. */
  .fine summary {
    list-style: none;
    gap: var(--space-1);
    margin-inline-start: calc(-1 * var(--space-2));
    padding-inline: var(--space-1) var(--space-3);
    color: var(--text-muted);
  }
  .fine summary::-webkit-details-marker {
    display: none;
  }
  .fine summary.on {
    color: var(--text);
  }
  @media (hover: hover) and (pointer: fine) {
    .fine summary:hover {
      color: var(--text);
    }
  }
  .disc {
    display: inline-flex;
  }
  @media (prefers-reduced-motion: no-preference) {
    .disc {
      transition: rotate var(--dur) var(--ease-out);
    }
  }
  .on .disc {
    rotate: 90deg;
  }
  .body {
    overflow-x: clip; /* handles at the view edges must not widen the page */
    display: grid;
    gap: var(--space-1);
    padding-top: var(--space-1); /* padding, not margin: the reveal measures this box */
  }
  .zoom {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }
  .hint {
    flex: 1;
    color: var(--text-muted);
    font-size: var(--text-sm);
  }
  .zoom-btns {
    display: flex;
    margin-inline-end: calc(-1 * var(--space-2));
  }
  .zoom-btns .btn {
    color: var(--text-muted);
  }
  .wave {
    position: relative;
    height: 96px;
    /* Room for the outer halves of the handles, so edge handles stay grabbable. */
    margin: 0 var(--space-5);
    border-radius: var(--radius-sm);
    background: var(--fill-1);
    user-select: none;
    -webkit-user-select: none;
    -webkit-touch-callout: none;
  }
  /* The open block's span: tint behind the peaks, between the handles. */
  .sel {
    position: absolute;
    top: 0;
    bottom: 0;
    background: var(--accent-soft);
    pointer-events: none;
  }
  canvas {
    position: relative; /* paints above .sel */
    display: block;
    width: 100%;
    height: 100%;
    touch-action: pan-y; /* vertical swipes scroll the page; taps seek */
    cursor: pointer;
  }
  .na {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    margin: 0;
    color: var(--text-muted);
    font-size: var(--text-sm);
    pointer-events: none;
  }
  .playhead {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 2px;
    margin-left: -1px;
    border-radius: 1px;
    background: var(--text);
    pointer-events: none;
  }
  .playhead.off {
    display: none;
  }
  /* Handles: a 44 px hit area outside the block; visually a 2 px edge line + a grip tab. */
  .handle {
    position: absolute;
    top: 0;
    bottom: 0;
    width: var(--target);
    touch-action: none;
    cursor: ew-resize;
  }
  /* Each handle's hit area lies outside the block, so they never overlap. */
  .handle.start {
    transform: translateX(-100%);
  }
  .handle::before {
    content: '';
    position: absolute;
    top: 0;
    bottom: 0;
    width: 2px;
    background: var(--accent);
  }
  .handle.start::before {
    right: -1px;
  }
  .handle.end::before {
    left: -1px;
  }
  .handle::after {
    content: '';
    position: absolute;
    top: 50%;
    width: 10px;
    height: 28px;
    margin-top: -14px;
    border-radius: var(--radius-pill);
    background: var(--accent);
    box-shadow: var(--shadow-1);
  }
  .handle.start::after {
    right: -1px;
    border-top-right-radius: 0;
    border-bottom-right-radius: 0;
  }
  .handle.end::after {
    left: -1px;
    border-top-left-radius: 0;
    border-bottom-left-radius: 0;
  }
  @media (prefers-reduced-motion: no-preference) {
    .handle::after {
      transition: scale var(--dur-press) var(--ease-out);
    }
    /* Grip grows a touch while held (feedback on press, not on release). */
    .handle:active::after {
      scale: 1.15;
    }
  }
  .handle:focus-visible {
    outline: 2px solid var(--focus);
    outline-offset: -2px;
    border-radius: var(--radius-sm);
  }
</style>
