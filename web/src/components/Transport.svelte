<script lang="ts">
  // Play/pause, playhead (0.1 s), scrubber, duration, and the collapse-video chevron.
  import type { Player } from '../lib/player.svelte';
  import { fmtTime } from '../lib/overlay';

  let { player }: { player: Player } = $props();

  const now = $derived(player.editor.currentTime);
  const dur = $derived(player.duration);
</script>

<div class="transport" role="group" aria-label="Playback">
  <button
    class="btn icon"
    type="button"
    aria-label={player.paused ? 'Play' : 'Pause'}
    onclick={() => player.toggle()}
  >
    {#if player.paused}
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z" /></svg>
    {:else}
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 5h4v14H7zM13 5h4v14h-4z" /></svg>
    {/if}
  </button>
  <span class="time" data-testid="playhead">{fmtTime(now)}</span>
  <input
    class="scrub"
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
  <span class="time muted" data-testid="duration">{fmtTime(dur)}</span>
  <button
    class="btn icon"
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
    <svg viewBox="0 0 24 24" aria-hidden="true" class={{ flip: player.hidden }}><path d="M6 15l6-6 6 6" /></svg>
  </button>
</div>

<style>
  .transport {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    padding: var(--space-1) 0;
  }
  .icon {
    padding: 0;
    flex: none;
  }
  svg {
    width: 22px;
    height: 22px;
    fill: currentColor;
  }
  svg path[d^='M6 15'] {
    fill: none;
    stroke: currentColor;
    stroke-width: 2.5;
    stroke-linecap: round;
    stroke-linejoin: round;
  }
  .flip {
    transform: rotate(180deg);
  }
  .time {
    font-variant-numeric: tabular-nums;
    font-size: var(--text-sm);
    min-width: 3.2em;
    text-align: center;
  }
  .scrub {
    flex: 1;
    min-width: 0;
    height: var(--target);
    margin: 0;
    accent-color: var(--accent);
  }
  @media (prefers-reduced-motion: no-preference) {
    .flip {
      transition: transform var(--dur) var(--ease);
    }
  }
</style>
