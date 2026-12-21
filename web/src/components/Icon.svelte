<script lang="ts" module>
  // The app's one icon set (polish plan P0.3; web/DESIGN.md §4). Original paths drawn on a
  // 24 px grid in the Lucide style: 1.75 px stroke, round caps and joins, currentColor.
  // Decorative only (aria-hidden): the button or link around an icon carries the name.
  // `fill` icons (play, pause, more) are also filled, so they read solid at small sizes.
  const ICONS = {
    // Triangle shifted left of the box centre so it looks centred (optical centre).
    play: { d: 'M7.5 5.5v13l11-6.5z', fill: true },
    pause: { d: 'M7 5.5h3v13H7zM14 5.5h3v13h-3z', fill: true },
    'chevron-up': { d: 'm6 15 6-6 6 6' },
    'chevron-down': { d: 'm6 9 6 6 6-6' },
    'chevron-left': { d: 'm15 18-6-6 6-6' },
    'chevron-right': { d: 'm9 18 6-6-6-6' },
    close: { d: 'M18 6 6 18M6 6l12 12' },
    more: {
      d: 'M4 12a1 1 0 1 0 2 0 1 1 0 1 0-2 0zM11 12a1 1 0 1 0 2 0 1 1 0 1 0-2 0zM18 12a1 1 0 1 0 2 0 1 1 0 1 0-2 0z',
      fill: true,
    },
    undo: { d: 'M9 14 4 9l5-5M4 9h10.5a5.5 5.5 0 0 1 0 11H11' },
    redo: { d: 'm15 14 5-5-5-5M20 9H9.5a5.5 5.5 0 0 0 0 11H13' },
    split: { d: 'M12 4v16M9 12H4m2.5-3L4 12l2.5 3M15 12h5m-2.5-3L20 12l-2.5 3' },
    merge: { d: 'M7 4v3.5a4.5 4.5 0 0 0 4.5 4.5h1A4.5 4.5 0 0 0 17 7.5V4M12 12v8m-3-3 3 3 3-3' },
    'set-start': { d: 'M5 5v14M19 12H9m4-4-4 4 4 4' },
    'set-end': { d: 'M19 5v14M5 12h10m-4-4 4 4-4 4' },
    minus: { d: 'M5 12h14' },
    plus: { d: 'M5 12h14M12 5v14' },
    download: { d: 'M12 4v11m-5-5 5 5 5-5M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3' },
    share: { d: 'M8.5 9.5H7a2 2 0 0 0-2 2V19a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-7.5a2 2 0 0 0-2-2h-1.5M12 3v11M8 7l4-4 4 4' },
    upload: { d: 'M12 15V4M7 9l5-5 5 5M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3' },
    check: { d: 'M5 12.5 9.5 17 19 7.5' },
    alert: { d: 'M12 7v6M12 17h.01' },
    'alert-circle': { d: 'M12 7.5v5M12 16.25h.01M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z' },
    keyboard: {
      d: 'M4 6h16a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2zM6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10',
    },
    // Save states (editor toolbar): saved, saving (upload arrow), offline (struck through).
    'cloud-check': { d: 'M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9zM9 14.5l2 2 4-4' },
    'cloud-up': { d: 'M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9zM12 17v-5.5m-2.5 2.5 2.5-2.5 2.5 2.5' },
    'cloud-off': { d: 'M17.5 19H9a7 7 0 0 1-5.2-11.7M9.4 5a7 7 0 0 1 6.3 5h1.8a4.5 4.5 0 0 1 3.3 7.5M3 3l18 18' },
    speakers: {
      d: 'M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21v-1a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v1M16 3.2a4 4 0 0 1 0 7.6M22 21v-1a5 5 0 0 0-3.5-4.8',
    },
  } satisfies Record<string, { d: string; fill?: boolean }>;

  export type IconName = keyof typeof ICONS;
</script>

<script lang="ts">
  let { name, size = 20 }: { name: IconName; size?: number } = $props();

  const icon: { d: string; fill?: boolean } = $derived(ICONS[name]);
</script>

<svg
  class="icon"
  width={size}
  height={size}
  viewBox="0 0 24 24"
  fill="none"
  stroke="currentColor"
  stroke-width="1.75"
  stroke-linecap="round"
  stroke-linejoin="round"
  aria-hidden="true"
  focusable="false"
>
  <path d={icon.d} fill={icon.fill ? 'currentColor' : 'none'} />
</svg>

<style>
  .icon {
    display: inline-block;
    flex: none;
    vertical-align: middle;
    overflow: visible;
  }
</style>
