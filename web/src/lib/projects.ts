// Project shapes (app/api/projects.py) and small display helpers.
import { ApiError } from './api';

export type ProjectStatus =
  | 'uploading'
  | 'queued'
  | 'ingesting'
  | 'transcribing'
  | 'translating'
  | 'ready'
  | 'failed';

/** Row of GET /api/projects. Times are epoch seconds. */
export interface ProjectSummary {
  id: string;
  title: string;
  status: ProjectStatus;
  created_at: number;
  expires_at: number;
  duration: number | null;
  thumbnail: string | null;
}

export interface Job {
  kind: string;
  state: string;
  progress: number;
  error: string | null;
}

/** GET /api/projects/{id}. */
export interface Project extends Omit<ProjectSummary, 'thumbnail'> {
  error: string | null;
  /** Present when the failure can be retried. */
  retryable?: boolean;
  job: Job | null;
}

export const STATUS_LABEL: Record<ProjectStatus, string> = {
  uploading: 'Upload incomplete',
  queued: 'Preparing',
  ingesting: 'Preparing',
  transcribing: 'Transcribing',
  translating: 'Translating',
  ready: 'Ready',
  failed: 'Failed',
};

export type Tone = 'ok' | 'busy' | 'bad' | 'idle';
export function statusTone(s: ProjectStatus): Tone {
  if (s === 'ready') return 'ok';
  if (s === 'failed') return 'bad';
  if (s === 'uploading') return 'idle';
  return 'busy';
}

/** "0:42", "2:59". */
export function formatDuration(sec: number | null | undefined): string {
  if (sec == null || !Number.isFinite(sec)) return '';
  const s = Math.round(sec);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

/** "expires in 14 h", "expires in 20 min", "expired". */
export function expiresIn(expiresAt: number, now = Date.now() / 1000): string {
  const left = expiresAt - now;
  if (left <= 0) return 'expired';
  if (left < 3600) return `expires in ${Math.max(1, Math.round(left / 60))} min`;
  return `expires in ${Math.floor(left / 3600)} h`;
}

/** The backend sends `{error: code}`; the mock sends `{error: message, code}`. */
export function errorCode(e: unknown): string {
  if (!(e instanceof ApiError)) return 'unknown';
  return e.code.startsWith('http_') ? e.message : e.code;
}

// Titles are never sent to the server (it does not trust client file names), so the
// file name is remembered on this device only.
const TITLES_KEY = 'subtitler.titles';

function readTitles(): Record<string, string> {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(TITLES_KEY) ?? '{}');
    return v && typeof v === 'object' ? (v as Record<string, string>) : {};
  } catch {
    return {};
  }
}

export function rememberTitle(id: string, fileName: string) {
  const t = readTitles();
  t[id] = fileName.replace(/\.[^.]{1,5}$/, '').slice(0, 80);
  try {
    localStorage.setItem(TITLES_KEY, JSON.stringify(t));
  } catch {
    /* storage disabled */
  }
}

export function forgetTitle(id: string) {
  const t = readTitles();
  if (!(id in t)) return;
  delete t[id];
  try {
    localStorage.setItem(TITLES_KEY, JSON.stringify(t));
  } catch {
    /* storage disabled */
  }
}

export function titleOf(p: { id: string; title: string; created_at: number }): string {
  if (p.title) return p.title;
  const local = readTitles()[p.id];
  if (local) return local;
  const d = new Date(p.created_at * 1000);
  return `Video from ${d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })} ${d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}`;
}
