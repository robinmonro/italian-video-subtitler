<script lang="ts">
  // Logomark (P1.1): an ink-blue tile (the video frame; --spk-1, the caption outline colour, in
  // both schemes so it matches the favicon and home-screen icon) with two caption lines, Italian
  // over a dimmer English. Same geometry as public/favicon.svg and the app icons. Decorative: the
  // surrounding link or heading carries the name.
  let { size = 24 }: { size?: number } = $props();
</script>

<svg
  class="logo"
  width={size}
  height={size}
  viewBox="0 0 32 32"
  aria-hidden="true"
  focusable="false"
>
  <rect class="tile" width="32" height="32" rx="8" />
  <rect class="line" x="7" y="16" width="18" height="4" rx="2" />
  <rect class="line line-2" x="10" y="22" width="12" height="4" rx="2" />
</svg>

<style>
  .logo {
    display: block;
    flex: none;
  }
  .tile {
    fill: var(--spk-1);
  }
  .line {
    fill: var(--on-speaker);
  }
  .line-2 {
    fill-opacity: 0.6;
  }
</style>
