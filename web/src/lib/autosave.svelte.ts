// Autosave for the caption editor (docs/WEBSITE_PLAN.md §4 "State" → Autosave).
//
// - Saves DEBOUNCE_MS after the last edit, and at once on field blur, tab hidden and pagehide
//   (keepalive, so the request can outlive the page).
// - One PUT in flight at a time; edits made meanwhile are sent right after it (coalesced);
//   flush() resolves once everything is saved (or saving stopped), so callers can await it.
// - PUT carries `If-Match: "v{version}"`; 409 → conflict (the dialog asks keep mine / take
//   theirs); 422 bad_markup → error naming the block, not resent until the next edit.
// - Network failure (or navigator.onLine false): the doc and its base version are kept in
//   localStorage ("Saved on this phone") and resent on `online`, on a retry timer, or on the
//   next edit. On load, `restore()` picks that draft up again.
import { ApiError, api } from './api';
import type { CaptionDoc, Editor } from './editor.svelte';

export type SaveStatus = 'saved' | 'saving' | 'offline' | 'error' | 'conflict';

export const DEBOUNCE_MS = 800;
export const RETRY_MS = 10_000;
export const DRAFT_PREFIX = 'subtitler.draft.';
/** Browsers cap keepalive bodies at 64 KB in total. */
const KEEPALIVE_MAX = 60_000;

/** The doc kept on this device while it can't be saved; `base` = server version it builds on. */
export interface Draft {
  base: number;
  doc: CaptionDoc;
  at: number;
}

type Store = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

export interface AutosaveOptions {
  storage?: Store | null;
  online?: () => boolean;
  debounceMs?: number;
  retryMs?: number;
}

function defaultStorage(): Store | null {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

const defaultOnline = () => (globalThis.navigator as Navigator | undefined)?.onLine !== false;

/** JSON with sorted keys and no `version`: do two docs say the same thing? */
function canonical(doc: CaptionDoc): string {
  const sort = (v: unknown): unknown => {
    if (Array.isArray(v)) return v.map(sort);
    if (v && typeof v === 'object') {
      const o = v as Record<string, unknown>;
      return Object.fromEntries(
        Object.keys(o)
          .sort()
          .map((k) => [k, sort(o[k])]),
      );
    }
    return v;
  };
  const { version: _v, ...rest } = doc;
  return JSON.stringify(sort(rest));
}

export function sameContent(a: CaptionDoc, b: CaptionDoc): boolean {
  return canonical(a) === canonical(b);
}

const isDoc = (v: unknown): v is CaptionDoc =>
  !!v && typeof v === 'object' && Array.isArray((v as CaptionDoc).blocks) && typeof (v as CaptionDoc).version === 'number';

export class Autosave {
  status: SaveStatus = $state('saved');
  /** Plain-language reason while status is 'error'. */
  message = $state('');
  /** The block the server rejected (bad markup), if any. */
  errorBlock: string | null = $state(null);
  /** The server's copy while status is 'conflict'. */
  theirs: CaptionDoc | null = $state.raw(null);

  readonly editor: Editor;
  readonly projectId: string;
  #storage: Store | null;
  #online: () => boolean;
  #debounceMs: number;
  #retryMs: number;

  /** editor.revision the server has; -1 = everything is unsaved (a restored draft). */
  #saved: number;
  /** A revision the server refused (422 etc.): not resent until the next edit. */
  #refused = -1;
  #timer: ReturnType<typeof setTimeout> | undefined;
  #retry: ReturnType<typeof setTimeout> | undefined;
  #inflight: Promise<void> | null = null;

  constructor(editor: Editor, projectId: string, opts: AutosaveOptions = {}) {
    this.editor = editor;
    this.projectId = projectId;
    this.#storage = opts.storage === undefined ? defaultStorage() : opts.storage;
    this.#online = opts.online ?? defaultOnline;
    this.#debounceMs = opts.debounceMs ?? DEBOUNCE_MS;
    this.#retryMs = opts.retryMs ?? RETRY_MS;
    this.#saved = editor.revision;
  }

  get key(): string {
    return DRAFT_PREFIX + this.projectId;
  }

  /** Edits the server doesn't have yet. */
  get pending(): boolean {
    return this.editor.revision !== this.#saved;
  }

  // ------------------------------------------------------------ lifecycle

  /**
   * Call right after loading the server doc into the editor. A local draft that differs
   * from it is restored: resent when it builds on this server version, else the conflict
   * dialog asks which copy to keep.
   */
  restore(server: CaptionDoc): void {
    this.#saved = this.editor.revision;
    const draft = this.readDraft();
    if (!draft) return;
    if (sameContent(draft.doc, server)) {
      this.#clearDraft();
      return;
    }
    this.editor.load({ ...draft.doc, version: server.version });
    this.#saved = -1;
    this.editor.dirty = true;
    if (draft.base === server.version) {
      void this.flush();
    } else {
      this.theirs = server;
      this.status = 'conflict';
    }
  }

  /** Call on every editor change (Editor.svelte watches editor.revision). */
  changed(): void {
    if (!this.pending || this.status === 'conflict') return;
    if (this.status !== 'offline') this.status = 'saving';
    clearTimeout(this.#timer);
    this.#timer = setTimeout(() => void this.flush(), this.#debounceMs);
  }

  /** Window listeners (online/offline, tab hidden, pagehide). Returns the cleanup. */
  attach(win: Window = window): () => void {
    const doc = win.document;
    const online = () => void this.flush();
    const offline = () => {
      if (this.pending && this.status !== 'conflict') this.#goOffline();
    };
    const hide = () => {
      if (!this.pending) return;
      this.writeDraft(); // in case the page dies before the keepalive PUT lands
      // Already offline: the copy on this phone is resent when the editor next opens.
      if (this.status !== 'offline') void this.flush({ keepalive: true });
    };
    const vis = () => {
      if (doc.visibilityState === 'hidden') hide();
    };
    win.addEventListener('online', online);
    win.addEventListener('offline', offline);
    win.addEventListener('pagehide', hide);
    doc.addEventListener('visibilitychange', vis);
    return () => {
      win.removeEventListener('online', online);
      win.removeEventListener('offline', offline);
      win.removeEventListener('pagehide', hide);
      doc.removeEventListener('visibilitychange', vis);
      clearTimeout(this.#retry);
      if (this.pending) void this.flush(); // leaving the editor: send what's left
      clearTimeout(this.#timer);
    };
  }

  // ------------------------------------------------------------ saving

  /**
   * Save now and resolve once nothing is pending, or the save stopped (offline, error,
   * conflict). Waits for a PUT already in flight, then sends what's left; concurrent
   * callers share requests. `keepalive` lets the request outlive the page (pagehide).
   */
  async flush(opts: { keepalive?: boolean } = {}): Promise<void> {
    clearTimeout(this.#timer);
    for (;;) {
      while (this.#inflight) await this.#inflight;
      if (!this.pending || this.status === 'conflict' || this.editor.revision === this.#refused) return;
      if (!this.#online()) {
        this.#goOffline();
        return;
      }
      this.#inflight = this.#put(opts.keepalive ?? false).finally(() => (this.#inflight = null));
      await this.#inflight;
      if (this.status !== 'saving') return; // saved, or stopped; 'saving' = edits made meanwhile
    }
  }

  async #put(keepalive: boolean): Promise<void> {
    const rev = this.editor.revision;
    const doc = this.editor.toJSON();
    this.status = 'saving';
    clearTimeout(this.#retry);
    try {
      const size = keepalive ? JSON.stringify(doc).length : 0;
      const r = await api.put<{ version: number }>(`/projects/${encodeURIComponent(this.projectId)}/captions`, doc, {
        headers: { 'If-Match': `"v${doc.version}"` },
        keepalive: keepalive && size < KEEPALIVE_MAX,
      });
      this.editor.doc.version = r.version;
      this.#saved = rev;
      this.#refused = -1;
      this.editor.dirty = this.pending;
      this.message = '';
      this.errorBlock = null;
      if (!this.pending) {
        this.status = 'saved';
        this.#clearDraft();
      } // else: edits made while this PUT was in flight; flush() sends them next

    } catch (e) {
      this.#failed(e, rev);
    }
  }

  #failed(e: unknown, rev: number): void {
    const err = e instanceof ApiError ? e : new ApiError(0, 'network', String(e));
    const detail = (err.detail && typeof err.detail === 'object' ? err.detail : {}) as Record<string, unknown>;
    const code = typeof detail.error === 'string' ? detail.error : err.code;
    if (err.status === 0 || err.status === 429 || err.status >= 500) {
      this.#goOffline();
      return;
    }
    if (err.status === 409 && isDoc(detail.doc)) {
      this.writeDraft(); // a reload keeps "mine" until the user chooses
      this.theirs = detail.doc;
      this.status = 'conflict';
      return;
    }
    this.#refused = rev;
    this.writeDraft();
    this.status = 'error';
    this.errorBlock = null;
    if (code === 'bad_markup') {
      const id = typeof detail.block_id === 'string' ? detail.block_id : null;
      const why = typeof detail.message === 'string' ? detail.message : 'check the correction marks';
      const i = id ? this.editor.doc.blocks.findIndex((b) => b.id === id) : -1;
      this.errorBlock = id;
      this.message = `Not saved: caption ${i >= 0 ? i + 1 : (id ?? '?')} has a markup problem (${why}). Edit it to try again.`;
    } else if (err.status === 401) {
      this.message = 'Not saved: you were signed out. Your edits are kept on this phone. Sign in to send them.';
    } else {
      this.message = `Not saved (${code}). Your next edit will try again.`;
    }
  }

  #goOffline(): void {
    this.writeDraft();
    this.status = 'offline';
    clearTimeout(this.#retry);
    this.#retry = setTimeout(() => void this.flush(), this.#retryMs);
  }

  // ------------------------------------------------------------ conflict

  /** Overwrite the server copy with ours. */
  keepMine(): void {
    const theirs = this.theirs;
    if (!theirs) return;
    this.editor.doc.version = theirs.version;
    this.theirs = null;
    if (!this.pending) this.#saved = -1;
    this.#refused = -1;
    this.status = 'saving';
    void this.flush();
  }

  /** Drop our edits and load the server copy (clears the undo stack). */
  takeTheirs(): void {
    const theirs = this.theirs;
    if (!theirs) return;
    this.editor.load(theirs);
    this.#saved = this.editor.revision;
    this.#refused = -1;
    this.theirs = null;
    this.message = '';
    this.errorBlock = null;
    this.status = 'saved';
    this.#clearDraft();
  }

  // ------------------------------------------------------------ local draft

  readDraft(): Draft | null {
    try {
      const v: unknown = JSON.parse(this.#storage?.getItem(this.key) ?? 'null');
      const d = v as Draft | null;
      return d && typeof d.base === 'number' && isDoc(d.doc) ? d : null;
    } catch {
      return null;
    }
  }

  writeDraft(): void {
    const draft: Draft = { base: this.editor.doc.version, doc: this.editor.toJSON(), at: Date.now() };
    try {
      this.#storage?.setItem(this.key, JSON.stringify(draft));
    } catch {
      /* storage full or disabled */
    }
  }

  #clearDraft(): void {
    try {
      this.#storage?.removeItem(this.key);
    } catch {
      /* storage disabled */
    }
  }
}
