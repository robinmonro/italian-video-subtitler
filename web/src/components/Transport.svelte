<script lang="ts">
  // Play/pause, playhead (0.1 s), scrubber, duration, and the collapse-video chevron.
  import type { Player } from '../lib/player.svelte';
  import { fmtTime } from '../lib/overlay';
  import Icon from './Icon.svelte';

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
    <Icon name={player.paused ? 'play' : 'pause'} size={22} />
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
    <span class={['chev', { flip: player.hidden }]}><Icon name="chevron-up" size={22} /></span>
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
  .chev {
    display: inline-flex;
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
