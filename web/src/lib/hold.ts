// Press-and-hold repeat for ±0.1 s buttons: fires once on press, then after HOLD_DELAY
// repeats with an accelerating rate until release. Keyboard activation (click with
// detail 0) fires once. `fn` gets a group id that is the same for one whole press, so
// the editor can merge a hold into one undo entry.

export const HOLD_DELAY = 400;
const FIRST_INTERVAL = 160;
const MIN_INTERVAL = 35;
const ACCEL = 0.85;

let presses = 0;

/** Attachment: `{@attach hold((group) => …)}`. */
export function hold(fn: (group: string) => void) {
  return (node: HTMLElement) => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    let group = '';
    const disabled = () => (node as HTMLButtonElement).disabled;

    const stop = () => {
      clearTimeout(timer);
      timer = undefined;
    };
    const tick = (interval: number) => {
      timer = setTimeout(() => {
        if (disabled()) return stop();
        fn(group);
        tick(Math.max(MIN_INTERVAL, interval * ACCEL));
      }, interval);
    };
    const down = (e: PointerEvent) => {
      if (e.button !== 0 || disabled()) return;
      stop();
      group = `hold${++presses}`;
      fn(group);
      timer = setTimeout(() => tick(FIRST_INTERVAL), HOLD_DELAY - FIRST_INTERVAL);
    };
    const click = (e: MouseEvent) => {
      if (e.detail === 0) fn(`key${++presses}`); // Enter/Space; pointer presses fire on down
    };
    const noMenu = (e: Event) => e.preventDefault(); // Android long-press menu
    const ends = ['pointerup', 'pointercancel', 'pointerleave', 'blur'];

    node.addEventListener('pointerdown', down);
    node.addEventListener('click', click);
    node.addEventListener('contextmenu', noMenu);
    for (const ev of ends) node.addEventListener(ev, stop);
    return () => {
      stop();
      node.removeEventListener('pointerdown', down);
      node.removeEventListener('click', click);
      node.removeEventListener('contextmenu', noMenu);
      for (const ev of ends) node.removeEventListener(ev, stop);
    };
  };
}
