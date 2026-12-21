// Shared playback state for the editor: VideoPane owns the <video>, Transport drives it.
import type { Editor } from './editor.svelte';

export class Player {
  el: HTMLVideoElement | null = null;
  paused = $state(true);
  duration = $state(0);
  /** Collapsed with the chevron. */
  collapsed = $state(false);
  /** Collapsed because a text field is focused and the on-screen keyboard is open. */
  keyboard = $state(false);
  hidden = $derived(this.collapsed || this.keyboard);

  readonly editor: Editor;

  constructor(editor: Editor) {
    this.editor = editor;
  }

  toggle(): void {
    const v = this.el;
    if (!v) return;
    if (v.paused || v.ended) v.play().catch(() => (this.paused = true));
    else v.pause();
  }

  seek(t: number): void {
    const max = this.duration || Infinity;
    const c = Math.min(Math.max(0, t), max);
    if (this.el) this.el.currentTime = c;
    this.editor.currentTime = c;
  }
}
