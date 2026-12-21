// Editor store for the caption document (docs/WEBSITE_PLAN.md §3, §4 "State").
// Every edit is a command made of splice patches; undo applies their inverses.

export interface Speaker {
  id: string;
  name: string;
  color: string;
}

/** [start, end, text] of one transcribed word. */
export type Word = [number, number, string];

export interface Block {
  id: string;
  start: number;
  end: number;
  /** Speaker id, or null for a plain note (plain dark outline). */
  speaker: string | null;
  lang: string;
  it: string;
  en: string;
  words?: Word[];
}

export interface CaptionStyle {
  size: number;
  position: string;
  y: number | null;
}

export interface ExportSettings {
  captions: 'both' | 'it' | 'en';
  aspect: string;
  fill: string;
  fill_color: string;
  fps: string | number;
  whatsapp: boolean;
}

export interface CaptionDoc {
  schema: number;
  version: number;
  speakers: Speaker[];
  detected_speakers: boolean;
  blocks: Block[];
  style: CaptionStyle;
  export: ExportSettings;
}

export type Field = 'it' | 'en';
export type Edge = 'start' | 'end';
export type SplitAt = { char: number; field?: Field } | { time: number };

/** Shortest allowed caption, in seconds. */
export const MIN_DUR = 0.3;
export const UNDO_LIMIT = 100;
/** Typing on one block+field within this window (from the entry's first keystroke) is one undo entry. */
export const COALESCE_MS = 1000;
export const COLOR_RE = /^#[0-9a-f]{6}$/;
/** Matches the burned-in outline colours in subtitler_core.SPEAKERS. */
export const PALETTE = ['#142d78', '#8c0a14', '#6a1b9a', '#c25e00', '#00796b', '#ad1457'];
/** Server limits (app/captions.py MAX_SPEAKERS, MAX_NAME). */
export const MAX_SPEAKERS = 6;
export const MAX_NAME = 30;

type Patch =
  | { kind: 'blocks'; index: number; remove: Block[]; insert: Block[] }
  | { kind: 'speakers'; index: number; remove: Speaker[]; insert: Speaker[] }
  | { kind: 'settings'; index: 0; remove: Settings[]; insert: Settings[] };

/** Export + style settings (one undo patch kind). */
type Settings = Pick<CaptionDoc, 'export' | 'style'>;

interface Command {
  label: string;
  patches: Patch[];
}

const r3 = (x: number): number => Math.round(x * 1000) / 1000;
const clone = <T>(x: T): T => structuredClone(x);

function invert(p: Patch): Patch {
  return { ...p, remove: p.insert, insert: p.remove } as Patch;
}

function randomId(): string {
  const a = new Uint8Array(3);
  crypto.getRandomValues(a);
  return 'b' + Array.from(a, (n) => n.toString(16).padStart(2, '0')).join('');
}

/** Whitespace boundaries in `text`: char positions where a split can happen. */
function boundaries(text: string): number[] {
  const out: number[] = [];
  for (const m of text.matchAll(/\s+/gu)) {
    const i = m.index;
    if (i > 0 && i + m[0].length < text.length) out.push(i);
  }
  return out;
}

/** Split `text` at the word boundary nearest to char position `pos`. */
function splitTextAt(text: string, pos: number): [string, string] {
  const t = text.trim();
  const lead = text.length - text.trimStart().length;
  const p = pos - lead;
  const bs = boundaries(t);
  if (!bs.length) return p >= t.length / 2 ? [t, ''] : ['', t];
  let best = bs[0];
  for (const b of bs) if (Math.abs(b - p) < Math.abs(best - p)) best = b;
  return [t.slice(0, best).trim(), t.slice(best).trim()];
}

/** Split `text` at the word boundary nearest to fraction `ratio` of its length. */
function splitTextRatio(text: string, ratio: number): [string, string] {
  const t = text.trim();
  return splitTextAt(t, ratio * t.length);
}

const joinText = (a: string, b: string): string => [a.trim(), b.trim()].filter(Boolean).join(' ');

export class Editor {
  doc: CaptionDoc = $state(emptyDoc());
  /** Playhead in seconds (set from requestVideoFrameCallback). */
  currentTime = $state(0);
  /** Video duration; end times are clamped to it. */
  duration = $state(Infinity);
  /** Bumped on every change to the doc's content, i.e. each time `dirty` is set (autosave watches it). */
  revision = $state(0);
  #dirty = $state(false);
  /** True after any edit since the last load()/markSaved(). Setting it true bumps `revision`. */
  get dirty(): boolean {
    return this.#dirty;
  }
  set dirty(v: boolean) {
    this.#dirty = v;
    if (v) this.revision++;
  }
  undoDepth = $state(0);
  redoDepth = $state(0);

  /** Index of the block under the playhead, or -1 (binary search on starts, then end check). */
  activeIndex = $derived.by(() => this.indexAt(this.currentTime));
  canUndo = $derived(this.undoDepth > 0);
  canRedo = $derived(this.redoDepth > 0);

  #undo: Command[] = [];
  #redo: Command[] = [];
  #typing: { key: string; since: number; cmd: Command } | null = null;

  constructor(doc?: CaptionDoc, duration?: number) {
    if (doc) this.load(doc);
    if (duration !== undefined) this.duration = duration;
  }

  /** Replace the document (e.g. after fetch or a 409 "take theirs"); clears history. */
  load(doc: CaptionDoc): void {
    this.doc = clone(doc);
    this.#undo = [];
    this.#redo = [];
    this.#typing = null;
    this.undoDepth = this.redoDepth = 0;
    this.dirty = false;
  }

  /** Plain copy of the doc for autosave. */
  toJSON(): CaptionDoc {
    return $state.snapshot(this.doc) as CaptionDoc;
  }

  /** Called after a successful save; `version` is the server's new version. */
  markSaved(version: number): void {
    this.doc.version = version;
    this.dirty = false;
  }

  // ------------------------------------------------------------ lookup

  indexOf(id: string): number {
    const i = this.doc.blocks.findIndex((b) => b.id === id);
    if (i === -1) throw new Error(`unknown block ${id}`);
    return i;
  }

  block(id: string): Block {
    return this.doc.blocks[this.indexOf(id)];
  }

  indexAt(t: number): number {
    const bs = this.doc.blocks;
    let lo = 0;
    let hi = bs.length - 1;
    let found = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (bs[mid].start <= t) {
        found = mid;
        lo = mid + 1;
      } else hi = mid - 1;
    }
    return found !== -1 && t < bs[found].end ? found : -1;
  }

  #speaker(id: string): number {
    const i = this.doc.speakers.findIndex((s) => s.id === id);
    if (i === -1) throw new Error(`unknown speaker ${id}`);
    return i;
  }

  // ------------------------------------------------------------ history

  #apply(p: Patch): void {
    if (p.kind === 'blocks') this.doc.blocks.splice(p.index, p.remove.length, ...clone(p.insert));
    else if (p.kind === 'speakers') this.doc.speakers.splice(p.index, p.remove.length, ...clone(p.insert));
    else Object.assign(this.doc, clone(p.insert[0]));
    this.dirty = true;
  }

  #run(label: string, patches: Patch[]): Command {
    const cmd: Command = { label, patches };
    for (const p of patches) this.#apply(p);
    this.#undo.push(cmd);
    if (this.#undo.length > UNDO_LIMIT) this.#undo.shift();
    this.#redo = [];
    this.#typing = null;
    this.#sync();
    return cmd;
  }

  /** Replace block `i` (and the `n - 1` after it) with `insert`. */
  #replace(label: string, i: number, n: number, insert: Block[]): Command {
    const remove = clone($state.snapshot(this.doc.blocks.slice(i, i + n))) as Block[];
    return this.#run(label, [{ kind: 'blocks', index: i, remove, insert: clone(insert) }]);
  }

  #sync(): void {
    this.undoDepth = this.#undo.length;
    this.redoDepth = this.#redo.length;
  }

  /** Undo the last command; returns its label (for the undo toast) or null. */
  undo(): string | null {
    const cmd = this.#undo.pop();
    if (!cmd) return null;
    for (const p of [...cmd.patches].reverse()) this.#apply(invert(p));
    this.#redo.push(cmd);
    this.#typing = null;
    this.#sync();
    return cmd.label;
  }

  redo(): string | null {
    const cmd = this.#redo.pop();
    if (!cmd) return null;
    for (const p of cmd.patches) this.#apply(p);
    this.#undo.push(cmd);
    this.#typing = null;
    this.#sync();
    return cmd.label;
  }

  // ------------------------------------------------------------ text

  setText(id: string, field: Field, text: string): void {
    const i = this.indexOf(id);
    const cur = this.doc.blocks[i];
    if (cur[field] === text) return;
    const next = { ...$state.snapshot(cur), [field]: text } as Block;
    this.#coalesce('text', `${id}:${field}`, i, next, COALESCE_MS);
  }

  /**
   * Replace block `i` with `next` as one undo entry, extending the top entry in place
   * when it has the same `key` and started less than `windowMs` ago (typing bursts,
   * long-press nudges).
   */
  #coalesce(label: string, key: string, i: number, next: Block, windowMs: number): void {
    const now = Date.now();
    const t = this.#typing;
    const top = this.#undo[this.#undo.length - 1];
    if (t && t.key === key && t.cmd === top && now - t.since < windowMs) {
      Object.assign(this.doc.blocks[i], clone(next));
      (t.cmd.patches[0] as Extract<Patch, { kind: 'blocks' }>).insert[0] = clone(next);
      this.dirty = true;
      return;
    }
    const cmd = this.#replace(label, i, 1, [next]);
    this.#typing = { key, since: now, cmd };
  }

  /**
   * Apply a server retranslation: each returned block's other-language line (EN for an
   * Italian block, IT for an English one) replaces ours, as one undo entry. When the
   * server's new `version` directly follows ours (nobody else saved meanwhile) it is
   * adopted, so the next autosave doesn't conflict with the server's own write.
   * Returns how many lines changed.
   */
  applyRetranslation(blocks: Pick<Block, 'id' | 'it' | 'en'>[], version?: number): number {
    if (version !== undefined && version === this.doc.version + 1) this.doc.version = version;
    const patches: Patch[] = [];
    for (const nb of blocks) {
      const i = this.doc.blocks.findIndex((b) => b.id === nb.id);
      if (i === -1) continue;
      const cur = $state.snapshot(this.doc.blocks[i]) as Block;
      const field: Field = cur.lang === 'en' ? 'it' : 'en';
      const text = nb[field] ?? '';
      if (text === cur[field]) continue;
      patches.push({ kind: 'blocks', index: i, remove: [cur], insert: [{ ...cur, [field]: text }] });
    }
    if (patches.length) this.#run('retranslate', patches);
    return patches.length;
  }

  // ------------------------------------------------------------ timing

  /** Set the start time, clamped to [prev.end, end - MIN_DUR] and ≥ 0. Returns the value used. */
  setStart(id: string, t: number, group?: string): number {
    const i = this.indexOf(id);
    const b = this.doc.blocks[i];
    const lo = Math.max(0, i > 0 ? this.doc.blocks[i - 1].end : 0);
    const v = r3(Math.min(Math.max(t, lo), b.end - MIN_DUR));
    if (v !== b.start) this.#timing(i, { ...$state.snapshot(b), start: v } as Block, group);
    return this.doc.blocks[i].start;
  }

  /** Set the end time, clamped to [start + MIN_DUR, next.start] and ≤ duration. Returns the value used. */
  setEnd(id: string, t: number, group?: string): number {
    const i = this.indexOf(id);
    const b = this.doc.blocks[i];
    const next = this.doc.blocks[i + 1];
    const hi = Math.min(next ? next.start : Infinity, this.duration);
    const v = r3(Math.max(Math.min(t, hi), b.start + MIN_DUR));
    if (v !== b.end) this.#timing(i, { ...$state.snapshot(b), end: v } as Block, group);
    return this.doc.blocks[i].end;
  }

  /**
   * Move one edge by `delta` seconds. Calls sharing a `group` (e.g. one long-press)
   * become a single undo entry while nothing else happens in between.
   */
  nudge(id: string, edge: Edge, delta: number, group?: string): number {
    const b = this.block(id);
    return edge === 'start' ? this.setStart(id, b.start + delta, group) : this.setEnd(id, b.end + delta, group);
  }

  #timing(i: number, next: Block, group?: string): void {
    if (group === undefined) this.#replace('timing', i, 1, [next]);
    else this.#coalesce('timing', `group:${group}:${next.id}`, i, next, Infinity);
  }

  // ------------------------------------------------------------ structure

  /**
   * Split a block in two. `{char, field}` splits that field's text at the nearest
   * word boundary; `{time}` splits at that time. The split time comes from the
   * transcript word timings when the block has them (snapped to the gap between
   * words), else proportionally by characters. The other text field(s) are split
   * at the same ratio, at their nearest word boundary. Returns the new block's id,
   * or null if the block is too short to split.
   */
  split(id: string, at: SplitAt): string | null {
    const i = this.indexOf(id);
    const b = $state.snapshot(this.doc.blocks[i]) as Block;
    if (b.end - b.start < 2 * MIN_DUR) return null;
    const words = b.words ?? [];
    const dur = b.end - b.start;
    let time: number;
    let ratio: number;
    let texts: Record<Field, [string, string]>;
    let wordCut: number | null = null;

    if ('char' in at) {
      const field = at.field ?? 'it';
      const [left, right] = splitTextAt(b[field], at.char);
      const nl = left ? left.split(/\s+/u).length : 0;
      const nr = right ? right.split(/\s+/u).length : 0;
      ratio = left.length + right.length ? left.length / (left.length + right.length + (left && right ? 1 : 0)) : 0.5;
      if (words.length > 1 && nl + nr > 0) {
        const j = Math.round((nl / (nl + nr)) * words.length);
        if (j > 0 && j < words.length) wordCut = j;
      }
      time = wordCut !== null ? (words[wordCut - 1][1] + words[wordCut][0]) / 2 : b.start + ratio * dur;
      const other: Field = field === 'it' ? 'en' : 'it';
      texts = { [field]: [left, right], [other]: splitTextRatio(b[other], ratio) } as Record<Field, [string, string]>;
    } else {
      time = at.time;
      if (words.length > 1) {
        let best = 1;
        const gap = (j: number) => (words[j - 1][1] + words[j][0]) / 2;
        for (let j = 2; j < words.length; j++) if (Math.abs(gap(j) - time) < Math.abs(gap(best) - time)) best = j;
        wordCut = best;
        time = gap(best);
        const chars = (ws: Word[]) => ws.reduce((n, w) => n + w[2].length + 1, 0);
        ratio = chars(words.slice(0, best)) / chars(words);
      } else {
        ratio = (time - b.start) / dur;
      }
      ratio = Math.min(Math.max(ratio, 0), 1);
      texts = { it: splitTextRatio(b.it, ratio), en: splitTextRatio(b.en, ratio) };
    }

    time = r3(Math.min(Math.max(time, b.start + MIN_DUR), b.end - MIN_DUR));
    const a: Block = { ...b, end: time, it: texts.it[0], en: texts.en[0] };
    const c: Block = { ...b, id: this.#newId(), start: time, it: texts.it[1], en: texts.en[1] };
    if (b.words) {
      const cut = wordCut ?? words.filter((w) => (w[0] + w[1]) / 2 < time).length;
      a.words = words.slice(0, cut);
      c.words = words.slice(cut);
    }
    this.#replace('split', i, 1, [a, c]);
    return c.id;
  }

  /** Merge a block with the next one. Returns false if it is the last block. */
  merge(id: string): boolean {
    const i = this.indexOf(id);
    if (i + 1 >= this.doc.blocks.length) return false;
    const [a, b] = $state.snapshot(this.doc.blocks.slice(i, i + 2)) as Block[];
    const m: Block = { ...a, end: b.end, it: joinText(a.it, b.it), en: joinText(a.en, b.en) };
    if (a.words || b.words) m.words = [...(a.words ?? []), ...(b.words ?? [])];
    this.#replace('merge', i, 2, [m]);
    return true;
  }

  delete(id: string): void {
    this.#replace('delete', this.indexOf(id), 1, []);
  }

  /**
   * Insert an empty block after `id` (or at the start when `id` is null), filling
   * the gap up to 2 s. Returns the new id, or null if the gap is under MIN_DUR.
   */
  insertAfter(id: string | null, text: Partial<Record<Field, string>> = {}): string | null {
    const bs = this.doc.blocks;
    const i = id === null ? -1 : this.indexOf(id);
    const prev = bs[i];
    const next = bs[i + 1];
    const start = prev ? prev.end : 0;
    const end = r3(Math.min(start + 2, next ? next.start : Infinity, this.duration));
    if (end - start < MIN_DUR - 1e-9) return null;
    const blk: Block = {
      id: this.#newId(),
      start,
      end,
      speaker: prev ? prev.speaker : next ? next.speaker : (this.doc.speakers[0]?.id ?? null),
      lang: (prev ?? next)?.lang ?? 'it',
      it: text.it ?? '',
      en: text.en ?? '',
    };
    this.#run('insert', [{ kind: 'blocks', index: i + 1, remove: [], insert: [blk] }]);
    return blk.id;
  }

  /**
   * Copy a block (text, speaker; not word timings) to just after it: into the gap that
   * follows (up to the block's own length), else by halving the block's time. Returns
   * the copy's id, or null if neither fits.
   */
  duplicate(id: string): string | null {
    const bs = this.doc.blocks;
    const i = this.indexOf(id);
    const b = $state.snapshot(bs[i]) as Block;
    const next = bs[i + 1];
    const gapEnd = Math.min(next ? next.start : Infinity, this.duration);
    const copy: Block = { ...b, id: this.#newId() };
    delete copy.words;
    if (gapEnd - b.end >= MIN_DUR - 1e-9) {
      copy.start = b.end;
      copy.end = r3(Math.min(b.end + (b.end - b.start), gapEnd));
      this.#run('duplicate', [{ kind: 'blocks', index: i + 1, remove: [], insert: [copy] }]);
      return copy.id;
    }
    if (b.end - b.start < 2 * MIN_DUR) return null;
    const mid = r3((b.start + b.end) / 2);
    const first: Block = { ...b, end: mid };
    if (b.words) first.words = b.words.filter((w) => (w[0] + w[1]) / 2 < mid);
    copy.start = mid;
    this.#replace('duplicate', i, 1, [first, copy]);
    return copy.id;
  }

  #newId(): string {
    const used = new Set(this.doc.blocks.map((b) => b.id));
    let id = randomId();
    while (used.has(id)) id = randomId();
    return id;
  }

  // ------------------------------------------------------------ export settings

  /** Change export settings (undoable; quick repeats of the same keys, e.g. a slider, coalesce). */
  setExport(change: Partial<ExportSettings>): void {
    this.#setSettings('export', { export: { ...$state.snapshot(this.doc.export), ...change } }, change);
  }

  /** Change caption style (size, position, y); same rules as setExport. */
  setStyle(change: Partial<CaptionStyle>): void {
    this.#setSettings('style', { style: { ...$state.snapshot(this.doc.style), ...change } }, change);
  }

  #setSettings(part: keyof Settings, change: Partial<Settings>, keys: object): void {
    const cur = $state.snapshot({ export: this.doc.export, style: this.doc.style }) as Settings;
    const next = { ...cur, ...change };
    if (JSON.stringify(next) === JSON.stringify(cur)) return;
    const key = `${part}:${Object.keys(keys).sort().join(',')}`;
    const now = Date.now();
    const t = this.#typing;
    if (t && t.key === key && t.cmd === this.#undo[this.#undo.length - 1] && now - t.since < COALESCE_MS) {
      (t.cmd.patches[0] as Extract<Patch, { kind: 'settings' }>).insert[0] = clone(next);
      Object.assign(this.doc, clone(next));
      this.dirty = true;
      return;
    }
    const cmd = this.#run(part, [{ kind: 'settings', index: 0, remove: [cur], insert: [clone(next)] }]);
    this.#typing = { key, since: now, cmd };
  }

  // ------------------------------------------------------------ speakers

  /**
   * Set a block's speaker (null: a plain note). With applyToFollowing, every later block
   * that had the same speaker as this one also changes ("this voice from here on is X").
   */
  setSpeaker(id: string, spk: string | null, opts: { applyToFollowing?: boolean } = {}): void {
    if (spk !== null) this.#speaker(spk);
    const p = this.#speakerPatch(id, spk, !!opts.applyToFollowing);
    if (p) this.#run(opts.applyToFollowing ? 'speaker-following' : 'speaker', [p]);
  }

  #speakerPatch(id: string, spk: string | null, following: boolean): Patch | null {
    const i = this.indexOf(id);
    const bs = this.doc.blocks;
    const old = bs[i].speaker;
    const last = following ? bs.length - 1 : i;
    let lastChanged = -1;
    for (let k = i; k <= last; k++) if (bs[k].speaker === old && old !== spk) lastChanged = k;
    if (lastChanged === -1) return null;
    const span = $state.snapshot(bs.slice(i, lastChanged + 1)) as Block[];
    const next = span.map((b, k) => (k === 0 || b.speaker === old ? { ...b, speaker: spk } : b));
    return { kind: 'blocks', index: i, remove: clone(span), insert: next };
  }

  /**
   * Add a speaker (next free letter id, first unused palette colour). With `assign`, the
   * new speaker is also set on that block (and optionally the following ones) in the same
   * undo entry. Throws at MAX_SPEAKERS. Returns its id.
   */
  addSpeaker(name?: string, color?: string, assign?: { block: string; applyToFollowing?: boolean }): string {
    const sp = this.doc.speakers;
    if (sp.length >= MAX_SPEAKERS) throw new Error(`at most ${MAX_SPEAKERS} speakers`);
    const used = new Set(sp.map((s) => s.id));
    let id = '';
    for (let n = 0; !id || used.has(id); n++) {
      id = String.fromCharCode(65 + (n % 26)) + (n >= 26 ? String(Math.floor(n / 26)) : '');
    }
    const colours = new Set(sp.map((s) => s.color));
    const c = color ? normColor(color) : (PALETTE.find((p) => !colours.has(p)) ?? PALETTE[sp.length % PALETTE.length]);
    const s: Speaker = { id, name: cleanName(name) || `Speaker ${sp.length + 1}`, color: c };
    const patches: Patch[] = [{ kind: 'speakers', index: sp.length, remove: [], insert: [s] }];
    const bp = assign && this.#speakerPatch(assign.block, id, !!assign.applyToFollowing);
    if (bp) patches.push(bp);
    this.#run('speaker-add', patches);
    return id;
  }

  /** Number of blocks using speaker `id`. */
  speakerUses(id: string): number {
    return this.doc.blocks.reduce((n, b) => n + (b.speaker === id ? 1 : 0), 0);
  }

  /**
   * Remove a speaker. If any block uses it, `reassignTo` (another speaker id, or null for
   * plain notes) is required and those blocks move to it, all in one undo entry.
   */
  deleteSpeaker(id: string, reassignTo?: string | null): void {
    const i = this.#speaker(id);
    if (reassignTo === id) throw new Error('reassign to another speaker');
    if (typeof reassignTo === 'string') this.#speaker(reassignTo);
    const patches: Patch[] = [];
    this.doc.blocks.forEach((b, k) => {
      if (b.speaker !== id) return;
      if (reassignTo === undefined) throw new Error('speaker is in use');
      const cur = $state.snapshot(b) as Block;
      patches.push({ kind: 'blocks', index: k, remove: [cur], insert: [{ ...cur, speaker: reassignTo }] });
    });
    patches.push({ kind: 'speakers', index: i, remove: [$state.snapshot(this.doc.speakers[i]) as Speaker], insert: [] });
    this.#run('speaker-delete', patches);
  }

  /** Rename (trimmed, at most MAX_NAME chars). `coalesce`: quick repeats (typing) are one undo entry. */
  renameSpeaker(id: string, name: string, opts: { coalesce?: boolean } = {}): void {
    const n = cleanName(name);
    if (!n) throw new Error('speaker name is empty');
    this.#setSpeakerField(id, { name: n }, 'speaker-rename', opts.coalesce);
  }

  /** Colour must be #rrggbb (upper case is accepted and stored lower case). `coalesce`: as renameSpeaker. */
  recolourSpeaker(id: string, color: string, opts: { coalesce?: boolean } = {}): void {
    this.#setSpeakerField(id, { color: normColor(color) }, 'speaker-colour', opts.coalesce);
  }

  #setSpeakerField(id: string, change: Partial<Speaker>, label: string, coalesce = false): void {
    const i = this.#speaker(id);
    const cur = $state.snapshot(this.doc.speakers[i]) as Speaker;
    const next = { ...cur, ...change };
    if (next.name === cur.name && next.color === cur.color) return;
    const key = `${label}:${id}`;
    const now = Date.now();
    const t = this.#typing;
    if (coalesce && t && t.key === key && t.cmd === this.#undo[this.#undo.length - 1] && now - t.since < COALESCE_MS) {
      (t.cmd.patches[0] as Extract<Patch, { kind: 'speakers' }>).insert[0] = clone(next);
      Object.assign(this.doc.speakers[i], clone(next));
      this.dirty = true;
      return;
    }
    const cmd = this.#run(label, [{ kind: 'speakers', index: i, remove: [cur], insert: [next] }]);
    if (coalesce) this.#typing = { key, since: now, cmd };
  }
}

function normColor(color: string): string {
  const c = color.trim().toLowerCase();
  if (!COLOR_RE.test(c)) throw new Error(`bad colour ${color} (use #rrggbb)`);
  return c;
}

function cleanName(name: string | undefined): string {
  return (name ?? '').replace(/\s+/gu, ' ').trim().slice(0, MAX_NAME);
}

export function emptyDoc(): CaptionDoc {
  return {
    schema: 1,
    version: 0,
    speakers: [{ id: 'A', name: 'Speaker 1', color: PALETTE[0] }],
    detected_speakers: false,
    blocks: [],
    style: { size: 1.0, position: 'bottom', y: null },
    export: { captions: 'both', aspect: 'source', fill: 'blur', fill_color: '#000000', fps: 'source', whatsapp: false },
  };
}
