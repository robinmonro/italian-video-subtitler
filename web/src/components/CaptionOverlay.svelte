<script lang="ts">
  // The active caption drawn over the video in DOM, laid out like the burn
  // (subtitler_core.Renderer via lib/overlay.ts): Poppins Bold, speaker-colour outline,
  // IT above EN, correction marks. Absolute positions come from the layout; CSS only paints.
  import type { Block, CaptionStyle, ExportSettings, Speaker } from '../lib/editor.svelte';
  import { layoutCaption, type Metrics } from '../lib/overlay';

  let {
    block,
    speakers,
    style,
    captions,
    left,
    top,
    width,
    height,
    burnW,
  }: {
    block: Block | null;
    speakers: Speaker[];
    style: CaptionStyle;
    captions: ExportSettings['captions'];
    left: number;
    top: number;
    width: number;
    height: number;
    /** Width the burn is rendered at (layout is computed there, then scaled to `width`). */
    burnW?: number;
  } = $props();

  const FAMILY = '"Poppins Caption"';
  let root: HTMLDivElement | undefined = $state();
  let fontReady = $state(false);

  $effect(() => {
    let alive = true;
    document.fonts
      .load(`700 24px ${FAMILY}`)
      .catch(() => [])
      .then(() => alive && (fontReady = true));
    return () => (alive = false);
  });

  let ctx: CanvasRenderingContext2D | null = null;
  const cache = new Map<string, Metrics>();
  function measure(text: string, px: number): Metrics {
    const key = `${px}|${text}`;
    let m = cache.get(key);
    if (m) return m;
    ctx ??= document.createElement('canvas').getContext('2d');
    if (!ctx) return { w: text.length * px * 0.6, l: 0, t: -px * 0.7, r: text.length * px * 0.6, b: 0 };
    ctx.font = `700 ${px}px ${FAMILY}`;
    const t = ctx.measureText(text);
    m = {
      w: t.width,
      l: -t.actualBoundingBoxLeft,
      t: -t.actualBoundingBoxAscent,
      r: t.actualBoundingBoxRight,
      b: t.actualBoundingBoxDescent,
    };
    cache.set(key, m);
    return m;
  }

  /** Distance from a text box's top to its baseline, with line-height = font size. */
  const baselines = new Map<number, number>();
  function baseline(px: number): number {
    let v = baselines.get(px);
    if (v !== undefined) return v;
    if (!root) return px * 0.85;
    const probe = document.createElement('span');
    probe.className = 'probe';
    probe.style.fontSize = probe.style.lineHeight = `${px}px`;
    probe.textContent = 'H';
    const mark = document.createElement('i');
    mark.className = 'mark';
    probe.append(mark);
    root.append(probe);
    v = mark.getBoundingClientRect().top - probe.getBoundingClientRect().top;
    probe.remove();
    baselines.set(px, v);
    return v;
  }

  const layout = $derived.by(() => {
    if (!fontReady || !block || !root) return null;
    const spk = speakers.find((s) => s.id === block.speaker);
    return layoutCaption(
      width,
      height,
      { it: block.it, en: block.en, speakerColor: spk?.color ?? null, style, captions },
      measure,
      burnW || width,
    );
  });

  const px = (n: number) => `${n}px`;
</script>

<div
  class="overlay"
  aria-hidden="true"
  data-testid="caption-overlay"
  data-ready={fontReady ? 'true' : null}
  data-block={layout && block ? block.id : null}
  bind:this={root}
  style:left={px(left)}
  style:top={px(top)}
  style:width={px(width)}
  style:height={px(height)}
>
  {#if layout}
    <div class="shadow" style:filter={`blur(${layout.shadowBlur}px)`}>
      {#each layout.texts as t, i (i)}
        <span
          class="t"
          style:left={px(t.x + layout.shadowOffset)}
          style:top={px(t.y + layout.shadowOffset - baseline(t.px))}
          style:font-size={px(t.px)}
          style:line-height={px(t.px)}>{t.text}</span
        >
      {/each}
    </div>
    {#each layout.texts as t, i (i)}
      <span
        class="t ink"
        style:left={px(t.x)}
        style:top={px(t.y - baseline(t.px))}
        style:font-size={px(t.px)}
        style:line-height={px(t.px)}
        style:color={t.color}
        style:--sc={t.stroke}
        style:--sw={px(t.strokeW * 2)}>{t.text}</span
      >
    {/each}
    {#each layout.lines as l, i (i)}
      <i
        class="x"
        style:left={px((l.x0 + l.x1) / 2 - Math.hypot(l.x1 - l.x0, l.y1 - l.y0) / 2)}
        style:top={px((l.y0 + l.y1) / 2 - l.width / 2)}
        style:width={px(Math.hypot(l.x1 - l.x0, l.y1 - l.y0))}
        style:height={px(l.width)}
        style:background={l.color}
        style:transform={`rotate(${Math.atan2(l.y1 - l.y0, l.x1 - l.x0)}rad)`}
      ></i>
    {/each}
  {/if}
</div>

<style>
  @font-face {
    font-family: 'Poppins Caption';
    font-weight: 700;
    font-style: normal;
    font-display: block;
    src: url('/fonts/Poppins-Bold-latin.woff2') format('woff2');
  }
  .overlay {
    position: absolute;
    overflow: hidden;
    pointer-events: none;
    font-family: 'Poppins Caption', sans-serif;
    font-weight: 700;
    contain: strict;
  }
  .shadow {
    position: absolute;
    inset: 0;
    color: rgba(0, 0, 0, 0.784);
  }
  .t {
    position: absolute;
    white-space: pre;
    font-synthesis: none;
  }
  .ink {
    -webkit-text-stroke: var(--sw) var(--sc);
    paint-order: stroke fill;
  }
  .x {
    position: absolute;
    transform-origin: 50% 50%;
  }
  .overlay :global(.probe) {
    position: absolute;
    left: 0;
    top: 0;
    visibility: hidden;
    white-space: pre;
  }
  .overlay :global(.mark) {
    display: inline-block;
    width: 0;
    height: 0;
    vertical-align: baseline;
  }
</style>
