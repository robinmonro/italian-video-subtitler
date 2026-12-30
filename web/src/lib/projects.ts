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
  /** From the uploaded file name ('' when none was sent). */
  title: string;
  status: ProjectStatus;
  created_at: number;
  expires_at: number;
  duration: number | null;
  /** True when POST /api/projects/{id}/retry can requeue the failed stage. */
  retryable: boolean;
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
  job: Job | null;
  /** Video size in pixels once ingest has read it; null before that. */
  w: number | null;
  h: number | null;
}

/** POST /api/projects/{id}/retry (202): the requeued stage. */
export interface RetryResult {
  project_id: string;
  stage: 'ingest' | 'transcribe' | 'translate';
}

/** Project status right after a retry of `stage` (app/jobs.py RETRY_STATUS). */
export const RETRY_STATUS: Record<RetryResult['stage'], ProjectStatus> = {
  ingest: 'queued',
  transcribe: 'transcribing',
  translate: 'translating',
};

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

/** "expires in 6 days", "expires in 14 h", "expires in 20 min", "expired". */
export function expiresIn(expiresAt: number, now = Date.now() / 1000): string {
  const left = expiresAt - now;
  if (left <= 0) return 'expired';
  if (left < 3600) return `expires in ${Math.max(1, Math.round(left / 60))} min`;
  if (left < 48 * 3600) return `expires in ${Math.floor(left / 3600)} h`;
  return `expires in ${Math.ceil(left / 86400)} days`;
}

/** The backend sends `{error: code}`; the mock sends `{error: message, code}`. */
export function errorCode(e: unknown): string {
  if (!(e instanceof ApiError)) return 'unknown';
  return e.code.startsWith('http_') ? e.message : e.code;
}

/** The server's title (the uploaded file name, cleaned), else "Video from <date>". */
export function titleOf(p: { title: string | null; created_at: number }): string {
  if (p.title) return p.title;
  const d = new Date(p.created_at * 1000);
  return `Video from ${d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })} ${d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}`;
}
