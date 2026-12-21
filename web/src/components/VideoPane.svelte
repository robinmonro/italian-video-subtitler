<script lang="ts">
  // The editor's video: playhead → editor.currentTime (requestVideoFrameCallback, with
  // timeupdate as the fallback), caption overlay sized to the picture, and auto-collapse
  // while a text field is focused with the on-screen keyboard open.
  import type { Editor } from '../lib/editor.svelte';
  import type { Player } from '../lib/player.svelte';
  import { burnWidth } from '../lib/overlay';
  import CaptionOverlay from './CaptionOverlay.svelte';

  let {
    editor,
    player,
    src,
    poster,
    compact = false,
  }: { editor: Editor; player: Player; src: string; poster: string; compact?: boolean } = $props();

  let video: HTMLVideoElement | undefined = $state();
  /** Picture rect inside the <video> box (object-fit: contain), in CSS px. */
  let pic = $state({ left: 0, top: 0, width: 0, height: 0, burnW: 0 });
  /** The video's own size: the stage takes its aspect ratio (portrait until the metadata loads). */
  let size = $state({ w: 9, h: 16 });

  const active = $derived(editor.activeIndex >= 0 ? editor.doc.blocks[editor.activeIndex] : null);

  function measure() {
    const v = video;
    if (!v) return;
    const ew = v.clientWidth;
    const eh = v.clientHeight;
    const vw = v.videoWidth || ew;
    const vh = v.videoHeight || eh;
    if (!ew || !eh || !vw || !vh) return void (pic = { left: 0, top: 0, width: 0, height: 0, burnW: 0 });
    const s = Math.min(ew / vw, eh / vh);
    const width = vw * s;
    const height = vh * s;
    pic = {
      left: v.offsetLeft + (ew - width) / 2,
      top: v.offsetTop + (eh - height) / 2,
      width,
      height,
      burnW: v.videoWidth ? burnWidth(v.videoWidth, v.videoHeight) : 0,
    };
  }

  // Playhead, duration, play state.
  $effect(() => {
    const v = video;
    if (!v) return;
    player.el = v;
    let frameHandle = 0;
    const sync = () => {
      editor.currentTime = v.currentTime;
    };
    // Frame-accurate while playing. When paused, currentTime (the exact seek target) wins:
    // a frame's timestamp can sit a hair before a block start the user just jumped to.
    const onFrame = (_now: number, meta: VideoFrameCallbackMetadata) => {
      if (!v.paused && !v.seeking) editor.currentTime = meta.mediaTime;
      frameHandle = v.requestVideoFrameCallback(onFrame);
    };
    const hasRvfc = 'requestVideoFrameCallback' in v;
    if (hasRvfc) frameHandle = v.requestVideoFrameCallback(onFrame);
    const onMeta = () => {
      if (Number.isFinite(v.duration)) {
        player.duration = v.duration;
        editor.duration = v.duration;
      }
      if (v.videoWidth && v.videoHeight) size = { w: v.videoWidth, h: v.videoHeight };
      measure();
    };
    const onPlay = () => (player.paused = false);
    const onPause = () => {
      player.paused = true;
      sync();
    };
    const events: [string, () => void][] = [
      ['loadedmetadata', onMeta],
      ['durationchange', onMeta],
      ['timeupdate', sync],
      ['seeked', sync],
      ['play', onPlay],
      ['pause', onPause],
      ['ended', onPause],
    ];
    for (const [e, f] of events) v.addEventListener(e, f);
    if (v.readyState >= 1) onMeta();
    const ro = new ResizeObserver(measure);
    ro.observe(v);
    return () => {
      for (const [e, f] of events) v.removeEventListener(e, f);
      if (hasRvfc) v.cancelVideoFrameCallback(frameHandle);
      ro.disconnect();
      if (player.el === v) player.el = null;
    };
  });

  // Keyboard open = a text field has focus and the visual viewport shrank well below
  // its height while nothing was being edited.
  $effect(() => {
    const vv = window.visualViewport;
    const height = () => vv?.height ?? window.innerHeight;
    let baseline = height();
    const editing = () => {
      const a = document.activeElement;
      if (a instanceof HTMLTextAreaElement) return true;
      if (a instanceof HTMLElement && a.isContentEditable) return true;
      return a instanceof HTMLInputElement && /^(text|search|email|url|tel|number|password)$/.test(a.type);
    };
    const check = () => {
      const h = height();
      if (!editing()) {
        baseline = h;
        player.keyboard = false;
      } else {
        player.keyboard = h < baseline - 120 && h < baseline * 0.85;
      }
    };
    const later = () => setTimeout(check, 0);
    vv?.addEventListener('resize', check);
    window.addEventListener('resize', check);
    document.addEventListener('focusin', check);
    document.addEventListener('focusout', later);
    return () => {
      vv?.removeEventListener('resize', check);
      window.removeEventListener('resize', check);
      document.removeEventListener('focusin', check);
      document.removeEventListener('focusout', later);
      player.keyboard = false;
    };
  });
</script>

<div
  class={['pane', { hidden: player.hidden, compact }]}
  id="video-pane"
  data-testid="video-pane"
  style:--ar={`${size.w} / ${size.h}`}
  style:--ar-n={size.w / size.h}
>
  <div class="stage" data-testid="video-stage">
    <!-- svelte-ignore a11y_media_has_caption -->
    <video bind:this={video} {src} {poster} playsinline preload="metadata" class="video"></video>
    <CaptionOverlay
      block={active}
      speakers={editor.doc.speakers}
      style={editor.doc.style}
      captions={editor.doc.export.captions}
      left={pic.left}
      top={pic.top}
      width={pic.width}
      height={pic.height}
      burnW={pic.burnW}
    />
  </div>
</div>

<style>
  /* The stage hugs the picture: its width comes from the height budget (--maxh) times the
     aspect ratio, clamped to the column, so a portrait clip gets no letterbox frame. */
  .pane {
    --maxh: 45svh; /* phone, browsing the list (svh: no resize while Safari's bars move) */
    width: fit-content;
    max-width: 100%;
    margin-inline: auto;
    border-radius: var(--radius-lg);
    overflow: hidden;
    background: var(--stage);
  }
  .pane.compact {
    --maxh: 30svh; /* phone, a caption is open: room for its fields */
  }
  /* Kept in the DOM (playback continues), just not shown. */
  .pane.hidden {
    height: 0;
    visibility: hidden;
  }
  .stage {
    position: relative;
  }
  .video {
    display: block;
    width: calc(var(--maxh) * var(--ar-n));
    max-width: 100%;
    height: auto;
    aspect-ratio: var(--ar);
    object-fit: contain;
    background: var(--stage);
  }
  /* Desktop: as tall as the window allows under the header, toolbar and transport. */
  @media (min-width: 768px) {
    .pane,
    .pane.compact {
      --maxh: max(
        16rem,
        calc(100svh - var(--header-h) - var(--ebar-h, 0px) - var(--transport-h, 3.25rem) - var(--space-3) - var(--space-7))
      );
    }
  }
</style>
