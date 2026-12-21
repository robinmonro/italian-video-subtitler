// Chunked, resumable upload (POST /api/uploads → PUT chunks → POST complete).
// Files are checked in the browser first (size, then duration via a detached <video>),
// so an over-long video never touches the network. The upload id is kept in localStorage
// keyed by file name/size/lastModified: picking the same file again resumes it.
import { ApiError, api } from './api';
import { errorCode } from './projects';

export const MAX_SECONDS = 180;
export const MAX_BYTES = 500 * 1024 * 1024;
const RESUME_KEY = 'subtitler.uploads';
const RETRY_DELAYS = [500, 1500]; // two retries per chunk

const TYPES: Record<string, string> = {
  mp4: 'video/mp4',
  m4v: 'video/mp4',
  mov: 'video/quicktime',
  webm: 'video/webm',
  mkv: 'video/x-matroska',
  '3gp': 'video/3gpp',
};

/** MIME type to declare: the browser's, or one guessed from the extension. */
export function mimeOf(file: { name: string; type: string }): string {
  if (file.type && file.type !== 'video/x-m4v') return file.type;
  const ext = file.name.split('.').pop()?.toLowerCase() ?? '';
  return TYPES[ext] ?? (file.type ? 'video/mp4' : 'application/octet-stream');
}

/** Duration in seconds, or null if the browser can't read it (the server checks again). */
export function readDuration(file: Blob, timeoutMs = 15_000): Promise<number | null> {
  return new Promise((resolve) => {
    const v = document.createElement('video');
    const url = URL.createObjectURL(file);
    const done = (d: number | null) => {
      clearTimeout(timer);
      v.onloadedmetadata = v.onerror = null;
      v.removeAttribute('src');
      v.load();
      URL.revokeObjectURL(url);
      resolve(d);
    };
    const timer = setTimeout(() => done(null), timeoutMs);
    v.preload = 'metadata';
    v.muted = true;
    v.onloadedmetadata = () => done(Number.isFinite(v.duration) ? v.duration : null);
    v.onerror = () => done(null);
    v.src = url;
  });
}

function mmss(sec: number): string {
  const s = Math.round(sec);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

/** A friendly reason to refuse the file, or null if it may be uploaded. */
export async function checkFile(
  file: File,
  duration: (f: File) => Promise<number | null> = readDuration,
): Promise<string | null> {
  if (file.size > MAX_BYTES) {
    return `This video is ${Math.round(file.size / 1024 / 1024)}\u00a0MB. The limit is 500\u00a0MB. Try a shorter clip or a lower-quality export.`;
  }
  if (file.size === 0) return 'This file is empty.';
  const d = await duration(file);
  if (d !== null && d > MAX_SECONDS + 0.5) {
    return `This video is ${mmss(d)} long. Videos can be up to 3 minutes. Trim it, then try again.`;
  }
  return null;
}

// --- resume records -----------------------------------------------------------

interface ResumeEntry {
  upload_id: string;
  project_id: string;
  name: string;
  size: number;
  lastModified: number;
}

function readResume(): ResumeEntry[] {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(RESUME_KEY) ?? '[]');
    return Array.isArray(v) ? (v as ResumeEntry[]) : [];
  } catch {
    return [];
  }
}

function writeResume(list: ResumeEntry[]) {
  try {
    if (list.length) localStorage.setItem(RESUME_KEY, JSON.stringify(list.slice(-5)));
    else localStorage.removeItem(RESUME_KEY);
  } catch {
    /* storage disabled: no resume */
  }
}

const sameFile = (e: ResumeEntry, f: File) =>
  e.name === f.name && e.size === f.size && e.lastModified === f.lastModified;

export function findResume(file: File): ResumeEntry | undefined {
  return readResume().find((e) => sameFile(e, file));
}

export function dropResume(uploadId: string) {
  writeResume(readResume().filter((e) => e.upload_id !== uploadId));
}

// --- upload -------------------------------------------------------------------

interface Created {
  upload_id: string;
  project_id: string;
  chunk_size: number;
}
interface Status extends Created {
  size: number;
  n_chunks: number;
  received: number[];
}

export interface UploadOptions {
  onProgress?: (sent: number, total: number) => void;
  /** Called once the upload id is known (so a cancel can delete the project). */
  onStart?: (projectId: string, uploadId: string, resumed: boolean) => void;
  signal?: AbortSignal;
  retryDelays?: number[];
}

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(signal.reason);
    const t = setTimeout(resolve, ms);
    signal?.addEventListener(
      'abort',
      () => {
        clearTimeout(t);
        reject(signal.reason);
      },
      { once: true },
    );
  });
}

const transient = (e: unknown) =>
  e instanceof ApiError && (e.status === 0 || e.status === 429 || e.status >= 500);

async function putChunk(id: string, n: number, body: Blob, delays: number[], signal?: AbortSignal) {
  for (let attempt = 0; ; attempt++) {
    try {
      return await api.put(`/uploads/${id}/chunks/${n}`, body, { signal });
    } catch (e) {
      if (attempt >= delays.length || !transient(e)) throw e;
      await sleep(delays[attempt], signal);
    }
  }
}

/** Upload (or resume) `file`. Resolves with the project id once processing is queued. */
export async function uploadFile(file: File, opts: UploadOptions = {}): Promise<string> {
  const { signal, onProgress } = opts;
  const delays = opts.retryDelays ?? RETRY_DELAYS;

  let st: Status | null = null;
  const prior = findResume(file);
  if (prior) {
    try {
      const s = await api.get<Status>(`/uploads/${prior.upload_id}`, { signal });
      if (s.size === file.size) st = s;
      else dropResume(prior.upload_id);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) dropResume(prior.upload_id);
      else throw e;
    }
  }
  if (!st) {
    // The server turns the file name into the project title (it never trusts it otherwise).
    const c = await api.post<Created>('/uploads', { size: file.size, type: mimeOf(file), name: file.name }, { signal });
    st = { ...c, size: file.size, n_chunks: Math.ceil(file.size / c.chunk_size), received: [] };
    writeResume([
      ...readResume().filter((e) => !sameFile(e, file)),
      { upload_id: c.upload_id, project_id: c.project_id, name: file.name, size: file.size, lastModified: file.lastModified },
    ]);
  }
  opts.onStart?.(st.project_id, st.upload_id, !!prior && st.received.length > 0);

  const { upload_id, chunk_size, n_chunks } = st;
  const slice = (n: number) => file.slice(n * chunk_size, Math.min(file.size, (n + 1) * chunk_size));
  const have = new Set(st.received);
  let sent = 0;
  for (const n of have) sent += slice(n).size;
  onProgress?.(sent, file.size);

  const sendMissing = async (list: number[]) => {
    for (const n of list) {
      const body = slice(n);
      await putChunk(upload_id, n, body, delays, signal);
      have.add(n);
      sent += body.size;
      onProgress?.(Math.min(sent, file.size), file.size);
    }
  };
  await sendMissing([...Array(n_chunks).keys()].filter((n) => !have.has(n)));

  for (let round = 0; ; round++) {
    try {
      await api.post(`/uploads/${upload_id}/complete`, undefined, { signal });
      break;
    } catch (e) {
      const missing = (e instanceof ApiError && (e.detail as { missing?: unknown })?.missing) || null;
      if (round > 0 || !Array.isArray(missing)) throw e;
      await sendMissing(missing.filter((n): n is number => typeof n === 'number'));
    }
  }
  dropResume(upload_id);
  return st.project_id;
}

/** Plain-language message for a failed upload. */
export function uploadErrorMessage(e: unknown): string {
  switch (errorCode(e)) {
    case 'too_large':
      return 'This video is over 500\u00a0MB. Try a shorter clip or a lower-quality export.';
    case 'unsupported_type':
      return 'This file type isn’t supported. Upload an MP4 or MOV video.';
    case 'disk_full':
      return 'The server is out of space right now. Try again later.';
    case 'budget_reached':
      return 'This month’s budget has been reached, so uploads are paused until next month.';
    case 'network':
      return 'Upload interrupted. Check your connection, then pick the same file to resume.';
    default:
      return 'Upload failed. Pick the same file again to resume.';
  }
}
