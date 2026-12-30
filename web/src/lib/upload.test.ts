import { afterEach, describe, expect, it, vi } from 'vitest';
import { formatDuration, expiresIn } from './projects';
import { MAX_BYTES, checkFile, mimeOf, uploadErrorMessage, uploadFile } from './upload';
import { ApiError } from './api';

const file = (bytes: number, name = 'clip.mp4', type = 'video/mp4') =>
  new File([new Uint8Array(bytes)], name, { type, lastModified: 1 });

describe('checkFile', () => {
  it('refuses > 3 min without needing the network', async () => {
    const msg = await checkFile(file(10), async () => 190);
    expect(msg).toMatch(/3:10 long/);
  });
  it('allows 3:00 and unknown durations', async () => {
    expect(await checkFile(file(10), async () => 180)).toBeNull();
    expect(await checkFile(file(10), async () => null)).toBeNull();
  });
  it('refuses > 500 MB before reading the duration', async () => {
    const big = { size: MAX_BYTES + 1, name: 'x.mp4', type: 'video/mp4' } as File;
    const dur = vi.fn(async () => 10);
    expect(await checkFile(big, dur)).toMatch(/500\sMB/);
    expect(dur).not.toHaveBeenCalled();
  });
});

describe('mimeOf', () => {
  it('uses the browser type or guesses from the extension', () => {
    expect(mimeOf({ name: 'a.mov', type: 'video/quicktime' })).toBe('video/quicktime');
    expect(mimeOf({ name: 'a.MOV', type: '' })).toBe('video/quicktime');
    expect(mimeOf({ name: 'a.m4v', type: 'video/x-m4v' })).toBe('video/mp4');
  });
});

describe('helpers', () => {
  it('formats duration and expiry', () => {
    expect(formatDuration(42.5)).toBe('0:43');
    expect(formatDuration(179)).toBe('2:59');
    expect(expiresIn(1000 + 14.5 * 3600, 1000)).toBe('expires in 14 h');
    expect(expiresIn(1000 + 6.5 * 86400, 1000)).toBe('expires in 7 days');
    expect(expiresIn(1000 + 600, 1000)).toBe('expires in 10 min');
    expect(expiresIn(900, 1000)).toBe('expired');
  });
  it('maps backend error codes', () => {
    expect(uploadErrorMessage(new ApiError(402, 'http_402', 'budget_reached'))).toMatch(/budget/);
    expect(uploadErrorMessage(new ApiError(507, 'http_507', 'disk_full'))).toMatch(/out of space/);
  });
});

describe('uploadFile', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('retries a transient chunk failure and re-sends chunks the server reports missing', async () => {
    const calls: string[] = [];
    let flaky = 1;
    let completes = 0;
    const json = (body: unknown, status = 200) =>
      new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit) => {
        calls.push(`${init.method} ${url}`);
        if (url === '/api/uploads') return json({ upload_id: 'u1', project_id: 'p1', chunk_size: 4 }, 201);
        if (url.endsWith('/chunks/1') && flaky-- > 0) return json({ error: 'boom' }, 503);
        if (url.includes('/chunks/')) return new Response(null, { status: 204 });
        if (url.endsWith('/complete')) {
          return completes++ === 0
            ? json({ error: 'missing_chunks', missing: [2] }, 409)
            : json({ project_id: 'p1', status: 'queued' });
        }
        return json({ error: 'not_found' }, 404);
      }),
    );
    const progress: number[] = [];
    const id = await uploadFile(file(10), { retryDelays: [0, 0], onProgress: (s) => progress.push(s) });
    expect(id).toBe('p1');
    expect(calls.filter((c) => c.includes('/chunks/')).map((c) => c.slice(-1))).toEqual(['0', '1', '1', '2', '2']);
    expect(calls.at(-1)).toBe('POST /api/uploads/u1/complete');
    expect(progress.at(-1)).toBe(10);
  });

  it('gives up after two retries', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url === '/api/uploads') {
          return new Response(JSON.stringify({ upload_id: 'u', project_id: 'p', chunk_size: 4 }), {
            status: 201,
            headers: { 'Content-Type': 'application/json' },
          });
        }
        throw new TypeError('network down');
      }),
    );
    await expect(uploadFile(file(8), { retryDelays: [0, 0] })).rejects.toMatchObject({ code: 'network' });
    expect(vi.mocked(fetch)).toHaveBeenCalledTimes(4); // create + 3 tries of chunk 0
  });
});
