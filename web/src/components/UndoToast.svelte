<script lang="ts">
  // "Split · Undo" toast (6 s) after structural edits. The live region is always in the DOM
  // so screen readers announce new messages. Hidden early once anything else changes the
  // undo stack (another edit or a global undo), so its Undo always undoes what it names.
  import type { Editor } from '../lib/editor.svelte';
  import { quintOut } from 'svelte/easing';
  import { prefersReducedMotion } from 'svelte/motion';
  import Icon from './Icon.svelte';

  const TOAST_MS = 6000;

  let { editor }: { editor: Editor } = $props();

  let message = $state('');
  let undoable = $state(false);
  let depth = -1;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let hovering = false;

  /** Show `msg`; with `undo`, the toast offers to undo the command just run. */
  export function show(msg: string, undo = true) {
    flung = null;
    offset = null;
    message = msg;
    undoable = undo;
    depth = editor.undoDepth;
    arm();
  }

  function arm() {
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (!hovering) message = '';
    }, TOAST_MS);
  }

  function hide() {
    clearTimeout(timer);
    message = '';
  }

  $effect(() => {
    if (undoable && message && editor.undoDepth !== depth) hide();
  });
  $effect(() => () => clearTimeout(timer));

  function undo() {
    editor.undo();
    hide();
  }

  // Enter: rise 16 px and fade in (~400 ms, ease-out). Exit: continue in the swipe direction,
  // or drop back 8 px; reduced motion = fade only.
  function enter(_node: Element) {
    const reduce = prefersReducedMotion.current;
    return {
      duration: reduce ? 150 : 400,
      easing: quintOut,
      css: (t: number, u: number) => `opacity: ${t}; transform: translateY(${reduce ? 0 : u * 16}px)`,
    };
  }
  function leave(node: Element) {
    const reduce = prefersReducedMotion.current;
    const w = (node as HTMLElement).offsetWidth;
    const [ox, oy] = reduce ? [0, 0] : flung ?? [0, 8];
    const [x, y] = [flung ? ox * w * 0.6 : ox, flung ? oy * 48 : oy];
    return {
      duration: reduce ? 150 : 260,
      easing: quintOut,
      css: (t: number, u: number) => `opacity: ${t}; transform: translate(${u * x}px, ${u * y}px)`,
    };
  }

  // Swipe to dismiss (touch and pen): sideways or down. The toast follows the finger after a
  // 6 px slop (so taps still reach Undo/Dismiss); release past a third of its width, 40 px down
  // or with a flick dismisses, otherwise it slides back.
  const SLOP = 6;
  const FLICK = 0.11; // px/ms
  let swipe: { id: number; x0: number; y0: number; t: number; x: number; y: number; vx: number; vy: number; live: boolean } | null =
    null;
  let offset: [number, number] | null = $state(null);
  /** Direction the toast was flung in ([±1, 0] or [0, 1]); null = not swiped. */
  let flung: [number, number] | null = null;

  function onDown(e: PointerEvent) {
    hovering = true; // pressed: the timer waits
    if (e.pointerType === 'mouse' || swipe) return;
    swipe = { id: e.pointerId, x0: e.clientX, y0: e.clientY, t: e.timeStamp, x: 0, y: 0, vx: 0, vy: 0, live: false };
  }
  function onMove(e: PointerEvent) {
    if (!swipe || e.pointerId !== swipe.id) return;
    const x = e.clientX - swipe.x0;
    const y = e.clientY - swipe.y0;
    if (!swipe.live) {
      if (Math.hypot(x, y) < SLOP) return;
      swipe.live = true;
      (e.currentTarget as Element).setPointerCapture(e.pointerId);
    }
    const dt = e.timeStamp - swipe.t;
    if (dt > 0) {
      swipe.vx = (x - swipe.x) / dt;
      swipe.vy = (y - swipe.y) / dt;
    }
    Object.assign(swipe, { x, y, t: e.timeStamp });
    // Upward pulls are damped: the toast has nowhere to go up.
    offset = [x, y >= 0 ? y : -12 * Math.log1p(-y / 12)];
  }
  function onUp(e: PointerEvent) {
    if (!swipe || e.pointerId !== swipe.id) return;
    const s = swipe;
    swipe = null;
    if (e.pointerType !== 'mouse') {
      hovering = false;
      arm();
    }
    if (!s.live) return;
    const w = (e.currentTarget as HTMLElement).offsetWidth;
    const recent = e.timeStamp - s.t < 100;
    const sideways = Math.abs(s.x) > Math.abs(s.y);
    if (sideways && (Math.abs(s.x) > w / 3 || (recent && Math.abs(s.vx) > FLICK))) flung = [Math.sign(s.x), 0];
    else if (!sideways && (s.y > 40 || (recent && s.vy > FLICK))) flung = [0, 1];
    if (flung) hide();
    else offset = null;
  }
  function onCancel(e: PointerEvent) {
    if (!swipe || e.pointerId !== swipe.id) return;
    swipe = null;
    offset = null;
  }
</script>

<div class="region" aria-live="polite" data-testid="undo-toast">
  {#if message}
    <div
      class={['toast', { swiping: offset !== null }]}
      role="group"
      aria-label="Notice"
      style:translate={offset ? `${offset[0]}px ${offset[1]}px` : null}
      in:enter
      out:leave
      onpointerenter={() => (hovering = true)}
      onpointerleave={(e) => {
        if (e.pointerType !== 'mouse') return; // touch: handled on pointerup
        hovering = false;
        arm();
      }}
      onpointerdown={onDown}
      onpointermove={onMove}
      onpointerup={onUp}
      onpointercancel={onCancel}
      onfocusin={() => (hovering = true)}
      onfocusout={() => {
        hovering = false;
        arm();
      }}
    >
      <span class="msg">{message}</span>
      {#if undoable}
        <button class="btn btn-ghost btn-sm undo" type="button" onclick={undo}>Undo</button>
      {/if}
      <button class="btn btn-ghost btn-sm btn-icon close" type="button" aria-label="Dismiss" onclick={hide}>
        <Icon name="close" size={18} />
      </button>
    </div>
  {/if}
</div>

<style>
  .region {
    position: fixed;
    left: 50%;
    bottom: max(var(--space-4), calc(env(safe-area-inset-bottom) + var(--space-2)));
    transform: translateX(-50%);
    z-index: 20;
    width: min(26rem, calc(100% - 2 * var(--space-4)));
    pointer-events: none;
  }
  .toast {
    pointer-events: auto;
    display: flex;
    align-items: center;
    gap: var(--space-1);
    min-height: calc(var(--target) + var(--space-2));
    padding: var(--space-1) var(--space-1) var(--space-1) var(--space-4);
    border-radius: var(--radius-lg);
    background: var(--surface-3);
    color: var(--text);
    box-shadow: var(--shadow-2);
    touch-action: none; /* swipe surface */
    transition: translate var(--dur-sheet) var(--ease-drawer);
  }
  .toast.swiping {
    transition: none;
  }
  .msg {
    flex: 1;
    min-width: 0;
    padding: var(--space-2) 0;
  }
  .undo {
    color: var(--accent);
    font-weight: 600;
  }
  .close {
    color: var(--text-muted);
  }
  @media (prefers-color-scheme: dark) {
    .toast {
      box-shadow:
        0 0 0 1px var(--border),
        var(--shadow-2);
    }
  }
</style>
