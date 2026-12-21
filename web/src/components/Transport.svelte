<script lang="ts">
  // Play/pause, playhead (0.1 s), scrubber, duration, and the collapse-video chevron.
  // The scrubber is a native range input (keyboard, screen readers, E2E `fill`) under a drawn
  // track; pointer input is handled on the 44 px wrapper so a tap anywhere on the track seeks
  // (iOS range inputs only move by dragging the thumb).
  import type { Player } from '../lib/player.svelte';
  import { fmtTime } from '../lib/overlay';
  import Icon from './Icon.svelte';

  let { player }: { player: Player } = $props();

  const now = $derived(player.editor.currentTime);
  const dur = $derived(player.duration);
  const progress = $derived(dur ? Math.min(Math.max(now / dur, 0), 1) : 0);

  /** One decorative mark per caption start, in its speaker's colour. */
  const ticks = $derived.by(() => {
    if (!dur) return [];
    const colours = new Map(player.editor.doc.speakers.map((s) => [s.id, s.color]));
    return player.editor.doc.blocks
      .filter((b) => b.start >= 0 && b.start <= dur)
      .map((b) => ({ id: b.id, at: b.start / dur, colour: (b.speaker && colours.get(b.speaker)) || null }));
  });

  let rail: HTMLDivElement | undefined = $state();
  let input: HTMLInputElement | undefined = $state();
  let dragging = $state(false);
  /** Where a touch started: restored if the browser takes the gesture over for scrolling. */
  let startTime = 0;
  let moved = false;

  function seekTo(clientX: number) {
    if (!rail || !dur) return;
    const r = rail.getBoundingClientRect();
    const p = r.width ? Math.min(Math.max((clientX - r.left) / r.width, 0), 1) : 0;
    player.seek(Math.round(p * dur * 10) / 10);
  }

  function down(e: PointerEvent) {
    if (!dur || e.button !== 0 || dragging) return;
    if (e.currentTarget instanceof HTMLElement) e.currentTarget.setPointerCapture(e.pointerId);
    dragging = true;
    moved = false;
    startTime = now;
    if (e.pointerType === 'mouse') {
      e.preventDefault(); // no text selection while dragging
      input?.focus({ preventScroll: true }); // arrow keys keep nudging, like a native slider
    }
    seekTo(e.clientX);
  }

  function move(e: PointerEvent) {
    if (!dragging) return;
    moved = true;
    seekTo(e.clientX);
  }

  function up() {
    dragging = false;
  }

  function cancel() {
    // A vertical swipe that started on the track became a page scroll: undo the tap's seek.
    if (dragging && !moved) player.seek(startTime);
    dragging = false;
  }
</script>

<div class="transport" role="group" aria-label="Playback">
  <button
    class="btn btn-ghost btn-icon"
    type="button"
    aria-label={player.paused ? 'Play' : 'Pause'}
    onclick={() => player.toggle()}
  >
    <Icon name={player.paused ? 'play' : 'pause'} size={22} />
  </button>
  <span class="time now tnum" data-testid="playhead">{fmtTime(now)}</span>
  <!-- Pointer enhancement only: the range input inside is the accessible control. -->
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div
    class={['scrubber', { dragging, disabled: !dur }]}
    data-scrubber
    style:--p={progress}
    onpointerdown={down}
    onpointermove={move}
    onpointerup={up}
    onpointercancel={cancel}
    onlostpointercapture={up}
  >
    <div class="track" aria-hidden="true">
      <div class="fill"></div>
    </div>
    <div class="rail" aria-hidden="true" bind:this={rail}>
      {#each ticks as t (t.id)}
        <span class="tick" style:--at={t.at} style:--c={t.colour ?? 'var(--text-subtle)'}></span>
      {/each}
      <span class="thumb"></span>
    </div>
    <input
      bind:this={input}
      class="range"
      type="range"
      min="0"
      max={dur || 0}
      step="0.1"
      value={now}
      aria-label="Seek"
      aria-valuetext={`${fmtTime(now)} of ${fmtTime(dur)}`}
      disabled={!dur}
      oninput={(e) => player.seek(e.currentTarget.valueAsNumber)}
    />
  </div>
  <span class="time tnum muted" data-testid="duration">{fmtTime(dur)}</span>
  <button
    class="btn btn-ghost btn-icon"
    type="button"
    aria-controls="video-pane"
    aria-expanded={!player.hidden}
    aria-label={player.hidden ? 'Show video' : 'Hide video'}
    onclick={() => {
      if (player.hidden) {
        player.collapsed = false;
        player.keyboard = false;
      } else player.collapsed = true;
    }}
  >
    <span class={['chev', { flip: player.hidden }]}><Icon name="chevron-up" size={22} /></span>
  </button>
</div>

<style>
  .transport {
    display: flex;
    align-items: center;
    gap: var(--space-1);
    padding: var(--space-1) 0;
  }
  .btn-icon {
    flex: none;
  }
  .chev {
    display: inline-flex;
  }
  .flip {
    transform: rotate(180deg);
  }
  .time {
    flex: none;
    min-width: 3.4em;
    font-size: var(--text-sm);
    text-align: center;
  }
  .now {
    font-weight: 500;
  }

  /* Scrubber. --p (0–1) is the playhead; --r is the thumb radius: the thumb centre (and every
     tick) travels from --r to 100% − --r so neither pokes past the track ends. */
  .scrubber {
    --r: 6px;
    --track: 4px;
    position: relative;
    flex: 1;
    min-width: 0;
    height: var(--target); /* the whole 44 px band is the hit area */
    margin: 0 var(--space-1);
    cursor: pointer;
    touch-action: pan-y; /* horizontal drags scrub; vertical swipes still scroll the page */
    user-select: none;
    -webkit-user-select: none;
  }
  .scrubber.disabled {
    cursor: default;
  }
  .track {
    position: absolute;
    left: 0;
    right: 0;
    top: 50%;
    height: var(--track);
    margin-top: calc(var(--track) / -2);
    border-radius: var(--radius-pill);
    background: var(--fill-2);
    overflow: hidden;
  }
  .fill {
    width: calc(var(--r) + var(--p) * (100% - 2 * var(--r)));
    height: 100%;
    background: var(--accent);
  }
  .rail {
    position: absolute;
    inset: 0 var(--r);
  }
  .tick {
    position: absolute;
    left: calc(var(--at) * 100%);
    top: calc(50% + var(--track) / 2 + 3px);
    width: 2px;
    height: 5px;
    margin-left: -1px;
    border-radius: 1px;
    background: var(--c);
    opacity: 0.85;
  }
  .thumb {
    position: absolute;
    left: calc(var(--p) * 100%);
    top: 50%;
    width: calc(2 * var(--r));
    height: calc(2 * var(--r));
    margin: calc(-1 * var(--r)) 0 0 calc(-1 * var(--r));
    border-radius: var(--radius-pill);
    background: var(--accent);
    box-shadow:
      0 0 0 2px var(--bg),
      var(--shadow-1);
  }
  .disabled .thumb {
    display: none;
  }
  .scrubber:has(.range:focus-visible) .thumb {
    outline: 2px solid var(--focus);
    outline-offset: 2px;
  }
  /* Kept for keyboard and assistive tech (and E2E `fill`); pointers are handled by .scrubber. */
  .range {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    margin: 0;
    opacity: 0;
    pointer-events: none;
  }
  @media (prefers-color-scheme: dark) {
    /* Speaker colours are dark (they match the burned outlines): lift them to read on dark. */
    .tick {
      background: color-mix(in oklab, var(--c) 55%, var(--text));
    }
  }
  @media (prefers-reduced-motion: no-preference) {
    .flip {
      transition: transform var(--dur) var(--ease);
    }
    .thumb {
      transition: scale var(--dur-fast) var(--ease-out);
    }
  }
  @media (prefers-reduced-motion: no-preference) and (hover: hover) and (pointer: fine) {
    .scrubber:not(.disabled):hover .thumb {
      scale: 1.15;
    }
  }
  @media (prefers-reduced-motion: no-preference) {
    /* Grows under the finger/cursor while held (after :hover so it wins). */
    .scrubber.dragging:not(.disabled) .thumb {
      scale: 1.4;
    }
  }
</style>
