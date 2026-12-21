import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Autosave, DEBOUNCE_MS, DRAFT_PREFIX, sameContent } from './autosave.svelte';
import { Editor, emptyDoc, type CaptionDoc } from './editor.svelte';

function doc(version = 3, it = 'Ciao a tutti'): CaptionDoc {
  const d = emptyDoc();
  d.version = version;
  d.blocks = [
    { id: 'b1', start: 0, end: 2, speaker: 'A', lang: 'it', it, en: 'Hi everyone' },
    { id: 'b2', start: 3, end: 5, speaker: 'A', lang: 'it', it: 'Perfetto', en: 'Perfect' },
  ];
  return d;
}

function memStorage() {
  const m = new Map<string, string>();
  return {
    m,
    getItem: (k: string) => m.get(k) ?? null,
    setItem: (k: string, v: string) => void m.set(k, v),
    removeItem: (k: string) => void m.delete(k),
  };
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

interface Call {
  ifMatch: string | null;
  body: CaptionDoc;
  keepalive: boolean;
}

/** Fake PUT /captions: `reply` decides each response; every call is recorded. */
function server(reply: (c: Call, n: number) => Response | Promise<Response>) {
  const calls: Call[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (_url: string, init: RequestInit) => {
      const h = init.headers as Record<string, string>;
      const c = { ifMatch: h['If-Match'] ?? null, body: JSON.parse(String(init.body)), keepalive: !!init.keepalive };
      calls.push(c);
      return reply(c, calls.length);
    }),
  );
  return calls;
}

/** Let pending promise chains (fetch → json → finally → next PUT) run. */
async function settle() {
  for (let i = 0; i < 20; i++) await vi.advanceTimersByTimeAsync(0);
}

let store: ReturnType<typeof memStorage>;
let online = true;

function setup(d = doc()) {
  const ed = new Editor(d, 10);
  const save = new Autosave(ed, 'p1', { storage: store, online: () => online, retryMs: 5000 });
  save.restore(d);
  return { ed, save };
}

/** Type into b1 and let autosave know (Editor.svelte does this from an $effect). */
function type(ed: Editor, save: Autosave, text: string) {
  ed.setText('b1', 'it', text);
  save.changed();
}

beforeEach(() => {
  vi.useFakeTimers();
  store = memStorage();
  online = true;
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('Autosave', () => {
  it('saves once, DEBOUNCE_MS after the last edit, with If-Match', async () => {
    const calls = server(() => json({ version: 4 }));
    const { ed, save } = setup();
    type(ed, save, 'Ciao');
    await vi.advanceTimersByTimeAsync(DEBOUNCE_MS - 100);
    type(ed, save, 'Ciao a voi');
    expect(save.status).toBe('saving');
    await vi.advanceTimersByTimeAsync(DEBOUNCE_MS - 100);
    expect(calls).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(200);
    expect(calls).toHaveLength(1);
    expect(calls[0].ifMatch).toBe('"v3"');
    expect(calls[0].body.blocks[0].it).toBe('Ciao a voi');
    expect(save.status).toBe('saved');
    expect(ed.doc.version).toBe(4);
    expect(ed.dirty).toBe(false);
  });

  it('keeps one request in flight and sends edits made meanwhile right after', async () => {
    let release!: () => void;
    const calls = server((_c, n) =>
      n === 1 ? new Promise((r) => (release = () => r(json({ version: 4 })))) : json({ version: 5 }),
    );
    const { ed, save } = setup();
    type(ed, save, 'one');
    void save.flush();
    type(ed, save, 'two');
    void save.flush();
    void save.flush();
    await vi.advanceTimersByTimeAsync(0);
    expect(calls).toHaveLength(1);
    release();
    await settle();
    expect(calls).toHaveLength(2);
    expect(calls[1].ifMatch).toBe('"v4"');
    expect(calls[1].body.blocks[0].it).toBe('two');
    await vi.advanceTimersByTimeAsync(DEBOUNCE_MS);
    expect(calls).toHaveLength(2);
    expect(save.status).toBe('saved');
    expect(ed.doc.version).toBe(5);
  });

  it('keeps the doc on this device when offline and resends later', async () => {
    let down = true;
    const calls = server(() => (down ? Promise.reject(new TypeError('Failed to fetch')) : json({ version: 4 })));
    const { ed, save } = setup();
    type(ed, save, 'offline edit');
    await save.flush();
    expect(save.status).toBe('offline');
    const draft = JSON.parse(store.m.get(DRAFT_PREFIX + 'p1') ?? 'null');
    expect(draft.base).toBe(3);
    expect(draft.doc.blocks[0].it).toBe('offline edit');

    down = false;
    await vi.advanceTimersByTimeAsync(5000); // retry timer
    expect(calls).toHaveLength(2);
    expect(save.status).toBe('saved');
    expect(store.m.has(DRAFT_PREFIX + 'p1')).toBe(false);
  });

  it('does not call the network while navigator.onLine is false', async () => {
    const calls = server(() => json({ version: 4 }));
    const { ed, save } = setup();
    online = false;
    type(ed, save, 'x');
    await save.flush();
    expect(calls).toHaveLength(0);
    expect(save.status).toBe('offline');
    online = true;
    await save.flush(); // the `online` event
    expect(calls).toHaveLength(1);
    expect(save.status).toBe('saved');
  });

  it('restores a local draft based on the server version and resends it', async () => {
    const calls = server(() => json({ version: 4 }));
    store.setItem(DRAFT_PREFIX + 'p1', JSON.stringify({ base: 3, doc: doc(3, 'local'), at: 1 }));
    const { ed, save } = setup(doc(3));
    expect(ed.doc.blocks[0].it).toBe('local');
    await settle();
    expect(calls).toHaveLength(1);
    expect(calls[0].ifMatch).toBe('"v3"');
    expect(save.status).toBe('saved');
  });

  it('drops a draft the server already has', () => {
    server(() => json({ version: 9 }));
    store.setItem(DRAFT_PREFIX + 'p1', JSON.stringify({ base: 3, doc: doc(3, 'same'), at: 1 }));
    const { save } = setup(doc(4, 'same'));
    expect(save.status).toBe('saved');
    expect(store.m.size).toBe(0);
  });

  it('asks when the server moved on since the draft', () => {
    server(() => json({ version: 9 }));
    store.setItem(DRAFT_PREFIX + 'p1', JSON.stringify({ base: 3, doc: doc(3, 'mine'), at: 1 }));
    const { ed, save } = setup(doc(5, 'theirs'));
    expect(save.status).toBe('conflict');
    expect(ed.doc.blocks[0].it).toBe('mine');
    expect(save.theirs?.blocks[0].it).toBe('theirs');
  });

  it('409 → keep mine re-PUTs with the server version', async () => {
    const calls = server((c) =>
      c.ifMatch === '"v3"' ? json({ error: 'version_conflict', doc: doc(7, 'theirs') }, 409) : json({ version: 8 }),
    );
    const { ed, save } = setup();
    type(ed, save, 'mine');
    await save.flush();
    expect(save.status).toBe('conflict');
    type(ed, save, 'mine 2'); // no saves while the dialog is open
    await vi.advanceTimersByTimeAsync(DEBOUNCE_MS * 2);
    expect(calls).toHaveLength(1);
    save.keepMine();
    await settle();
    expect(calls[1].ifMatch).toBe('"v7"');
    expect(calls[1].body.blocks[0].it).toBe('mine 2');
    expect(save.status).toBe('saved');
    expect(ed.doc.version).toBe(8);
  });

  it('409 → take theirs loads the server doc and clears undo', async () => {
    server(() => json({ error: 'version_conflict', doc: doc(7, 'theirs') }, 409));
    const { ed, save } = setup();
    type(ed, save, 'mine');
    await save.flush();
    save.takeTheirs();
    expect(ed.doc.blocks[0].it).toBe('theirs');
    expect(ed.doc.version).toBe(7);
    expect(ed.canUndo).toBe(false);
    expect(save.status).toBe('saved');
    expect(save.pending).toBe(false);
    expect(store.m.size).toBe(0);
  });

  it('422 bad_markup names the block and is not resent until the next edit', async () => {
    const calls = server((c) =>
      c.body.blocks[1].it.includes('{')
        ? json({ error: 'bad_markup', block_id: 'b2', message: 'unclosed {' }, 422)
        : json({ version: 4 }),
    );
    const { ed, save } = setup();
    ed.setText('b2', 'it', 'Perf{etto');
    save.changed();
    await vi.advanceTimersByTimeAsync(DEBOUNCE_MS);
    expect(save.status).toBe('error');
    expect(save.errorBlock).toBe('b2');
    expect(save.message).toContain('caption 2');
    expect(save.message).toContain('unclosed {');
    await save.flush();
    await vi.advanceTimersByTimeAsync(DEBOUNCE_MS * 3);
    expect(calls).toHaveLength(1);
    ed.setText('b2', 'it', 'Perfetto');
    save.changed();
    await vi.advanceTimersByTimeAsync(DEBOUNCE_MS);
    expect(calls).toHaveLength(2);
    expect(save.status).toBe('saved');
  });

  it('uses keepalive when asked (pagehide)', async () => {
    const calls = server(() => json({ version: 4 }));
    const { ed, save } = setup();
    type(ed, save, 'bye');
    await save.flush({ keepalive: true });
    expect(calls[0].keepalive).toBe(true);
  });

  it('sameContent ignores version and key order', () => {
    const a = doc(1);
    const b = JSON.parse(JSON.stringify({ ...doc(9), blocks: doc(9).blocks.map(({ en, ...x }) => ({ en, ...x })) }));
    expect(sameContent(a, b)).toBe(true);
    expect(sameContent(a, doc(1, 'other'))).toBe(false);
  });
});
