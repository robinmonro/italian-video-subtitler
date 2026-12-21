<script lang="ts">
  // Shared modal sheet (polish plan P3.1; web/DESIGN.md §4). A <dialog> opened with showModal()
  // (focus trap, inert page, Escape). Phones (< 768 px): bottom sheet with a grab handle and
  // drag-to-dismiss. ≥ 768 px: centred dialog. Enter is CSS (@starting-style); exit keeps the
  // dialog open in a `closing` state for ~70 % of --dur-sheet, then calls close(), so the
  // native `close` event (→ onclose) fires after the animation.
  //
  // Two ways to use it: mount it to open it and unmount on `onclose` (the default, open = true),
  // or keep it mounted and drive `open` (ConflictDialog). `dismissible = false`: no close button,
  // Escape/backdrop/drag do nothing, and a forced close (Chromium after repeated Escape) reopens.
  import type { Snippet } from 'svelte';
  import { untrack } from 'svelte';
  import Icon from './Icon.svelte';

  let {
    title,
    titleId,
    testid,
    describedby,
    open = true,
    dismissible = true,
    onclose,
    actions,
    children,
    footer,
  }: {
    title: string;
    /** id of the title heading (aria-labelledby); generated if omitted. */
    titleId?: string;
    testid?: string;
    describedby?: string;
    open?: boolean;
    dismissible?: boolean;
    /** Fired once the sheet has closed (after its exit animation). */
    onclose?: () => void;
    /** Extra header buttons, placed before the close button. */
    actions?: Snippet;
    children: Snippet;
    /** Pinned below the scrolling body (primary action). */
    footer?: Snippet;
  } = $props();

  const uid = $props.id();
  const headingId = $derived(titleId ?? `${uid}-title`);

  let dlg: HTMLDialogElement;
  let heading: HTMLHeadingElement;
  let closing = $state(false);
  /** Drag offset in px while a finger holds the handle (null = not dragging). */
  let drag: number | null = $state(null);
  let timer: ReturnType<typeof setTimeout> | undefined;

  $effect(() => {
    const want = open;
    untrack(() => {
      if (want && !dlg.open) show();
      else if (!want && dlg.open) close();
    });
  });
  $effect(() => () => {
    clearTimeout(timer);
    if (dlg.open) dlg.close();
  });

  function show() {
    clearTimeout(timer);
    closing = false;
    drag = null;
    dlg.showModal();
    // Focus the title, not the first button: no focus ring flashes on the close button, and a
    // screen reader starts at the top. Tab then moves into the controls.
    heading.focus({ preventScroll: true });
  }

  /** Animate out, then close the dialog (fires onclose). */
  export function close() {
    if (closing || !dlg?.open) return;
    closing = true;
    const ms = parseFloat(getComputedStyle(dlg).getPropertyValue('--dur-sheet')) || 450;
    clearTimeout(timer);
    timer = setTimeout(() => dlg.close(), ms * 0.7);
  }

  function onNativeClose() {
    clearTimeout(timer);
    closing = false;
    drag = null;
    if (!dismissible && open) {
      dlg.showModal(); // a required choice: reopen until it's made
      return;
    }
    onclose?.();
  }

  function onCancel(e: Event) {
    e.preventDefault(); // Escape: animate out instead of vanishing
    if (dismissible) close();
  }

  function onBackdrop(e: MouseEvent) {
    if (e.target === dlg && dismissible) close();
  }

  // Drag to dismiss (phones): the handle and header follow the finger; release past 30 % of the
  // height or with a downward flick dismisses, otherwise the CSS transition springs it back.
  let pointer = -1;
  let startY = 0;
  let lastY = 0;
  let lastT = 0;
  let velocity = 0;
  let height = 0;
  const FLICK = 0.11; // px/ms

  /** Damped pull past the top: the sheet gives a little, then resists. */
  const rubber = (px: number) => 24 * Math.log1p(px / 24);

  function onDown(e: PointerEvent) {
    if (!dismissible || closing || pointer !== -1 || e.button !== 0) return;
    if (!matchMedia('(max-width: 767.98px)').matches) return;
    if ((e.target as Element).closest('button, a, input, select, textarea')) return;
    pointer = e.pointerId;
    (e.currentTarget as Element).setPointerCapture(pointer);
    startY = lastY = e.clientY;
    lastT = e.timeStamp;
    velocity = 0;
    height = dlg.offsetHeight;
    drag = 0;
  }

  function onMove(e: PointerEvent) {
    if (e.pointerId !== pointer) return;
    const dt = e.timeStamp - lastT;
    if (dt > 0) velocity = (e.clientY - lastY) / dt;
    lastY = e.clientY;
    lastT = e.timeStamp;
    const dy = e.clientY - startY;
    drag = dy >= 0 ? dy : -rubber(-dy);
  }

  function onUp(e: PointerEvent) {
    if (e.pointerId !== pointer) return;
    pointer = -1;
    const d = drag ?? 0;
    const flick = velocity > FLICK && e.timeStamp - lastT < 100;
    drag = null; // the transition takes over from the current offset
    if (d > 0 && (d > height * 0.3 || flick)) close();
  }

  function onCancelDrag(e: PointerEvent) {
    if (e.pointerId !== pointer) return;
    pointer = -1;
    drag = null;
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog
  bind:this={dlg}
  class={['sheet', { closing, dragging: drag !== null }]}
  style:translate={drag !== null ? `0 ${drag}px` : null}
  aria-labelledby={headingId}
  aria-describedby={describedby}
  data-testid={testid}
  oncancel={onCancel}
  onclose={onNativeClose}
  onclick={onBackdrop}
>
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div
    class="top"
    onpointerdown={onDown}
    onpointermove={onMove}
    onpointerup={onUp}
    onpointercancel={onCancelDrag}
  >
    {#if dismissible}<div class="handle" aria-hidden="true"></div>{/if}
    <div class={['head', { bare: !dismissible }]}>
      <h2 id={headingId} bind:this={heading} tabindex="-1">{title}</h2>
      {@render actions?.()}
      {#if dismissible}
        <button class="btn btn-ghost btn-icon close" type="button" aria-label="Close" onclick={close}>
          <Icon name="close" />
        </button>
      {/if}
    </div>
  </div>
  <div class={['body', { last: !footer }]}>
    {@render children()}
  </div>
  {#if footer}
    <div class="foot">{@render footer()}</div>
  {/if}
</dialog>

<style>
  /* Phone first: a bottom sheet. */
  .sheet {
    --sheet-pad: var(--space-4);
    position: fixed;
    inset: auto 0 0;
    width: 100%;
    max-width: 100%;
    max-height: 90dvh;
    margin: 0;
    padding: 0;
    border: 0;
    border-radius: var(--radius-lg) var(--radius-lg) 0 0;
    background: var(--surface-3);
    color: var(--text);
    box-shadow: var(--shadow-2);
    overflow: clip; /* only .body scrolls */
    translate: 0 0;
    transition:
      translate var(--dur-sheet) var(--ease-drawer),
      opacity var(--dur-sheet) var(--ease-drawer);
  }
  .sheet[open] {
    display: flex;
    flex-direction: column;
  }
  @starting-style {
    .sheet[open] {
      translate: 0 calc(100% * var(--motion));
    }
  }
  .sheet.closing {
    translate: 0 calc(100% * var(--motion));
    transition-duration: calc(var(--dur-sheet) * 0.7);
  }
  .sheet.dragging {
    transition: none;
  }
  /* Reduced motion: no travel (--motion = 0 above), a fade instead. */
  @media (prefers-reduced-motion: reduce) {
    @starting-style {
      .sheet[open] {
        opacity: 0;
      }
    }
    .sheet.closing {
      opacity: 0;
    }
  }

  .sheet::backdrop {
    background: var(--scrim);
    opacity: 1;
    transition: opacity var(--dur-sheet) var(--ease-out);
  }
  @starting-style {
    .sheet[open]::backdrop {
      opacity: 0;
    }
  }
  .sheet.closing::backdrop {
    opacity: 0;
    transition-duration: calc(var(--dur-sheet) * 0.7);
  }

  .top {
    flex: none;
    touch-action: none; /* the handle area is a drag surface on phones */
  }
  .handle {
    width: 36px;
    height: 5px;
    margin: var(--space-2) auto 0;
    border-radius: var(--radius-pill);
    background: var(--fill-2);
  }
  .head {
    display: flex;
    align-items: center;
    gap: var(--space-1);
    min-height: calc(var(--target) + var(--space-2));
    padding: var(--space-1) var(--space-2) 0 var(--sheet-pad);
  }
  .head.bare {
    padding-top: var(--space-4); /* no handle above it */
  }
  h2 {
    flex: 1;
    min-width: 0;
    margin: 0;
    font-size: var(--text-lg);
    font-weight: 600;
  }
  h2:focus {
    outline: none; /* focused programmatically on open; it isn't a control */
  }
  .head :global(.btn-ghost) {
    color: var(--text-muted);
  }

  .body {
    position: relative; /* containing block for visually hidden inputs, so they scroll too */
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    overscroll-behavior: contain;
    padding: var(--space-2) var(--sheet-pad) var(--sheet-pad);
  }
  .body.last {
    padding-bottom: max(var(--sheet-pad), env(safe-area-inset-bottom));
  }
  .foot {
    flex: none;
    padding: var(--space-3) var(--sheet-pad) max(var(--sheet-pad), env(safe-area-inset-bottom));
  }

  /* Tablet and desktop: a centred dialog that scales in from 97 %. */
  @media (min-width: 768px) {
    .sheet {
      --sheet-pad: var(--space-5);
      inset: 0;
      width: min(32rem, 100% - 2 * var(--space-5));
      max-height: min(85dvh, 48rem);
      margin: auto;
      border-radius: var(--radius-lg);
      scale: 1;
      transition:
        scale var(--dur-sheet) var(--ease-drawer),
        opacity var(--dur-sheet) var(--ease-drawer);
    }
    @starting-style {
      .sheet[open] {
        opacity: 0;
        scale: calc(1 - 0.03 * var(--motion));
      }
    }
    .sheet.closing {
      opacity: 0;
      scale: calc(1 - 0.03 * var(--motion));
      transition-duration: calc(var(--dur-sheet) * 0.7);
    }
    .handle {
      display: none; /* drag-to-dismiss is a phone gesture */
    }
    .head,
    .head.bare {
      padding-top: var(--space-3);
    }
    .foot {
      padding-bottom: var(--sheet-pad);
    }
    .body.last {
      padding-bottom: var(--sheet-pad);
    }
  }

  @media (prefers-color-scheme: dark) {
    .sheet {
      /* Dark raises by lightness; a hairline keeps the edge against the scrim. */
      box-shadow: 0 0 0 1px var(--border-subtle), var(--shadow-2);
    }
  }
</style>
