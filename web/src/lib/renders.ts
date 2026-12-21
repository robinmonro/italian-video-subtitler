// Renders (app/api/renders.py): start an export, poll its status, fetch the preview frame.
// Shared by the export sheet (editor chunk) and the Export view (its own chunk).
import { api, ApiError } from './api';
import type { CaptionStyle, ExportSettings } from './editor.svelte';

export interface RenderStatus {
  id: string;
  project_id: string;
  state: 'queued' | 'rendering' | 'done' | 'failed';
  progress: number;
  bytes: number | null;
  error: string | null;
  reused?: boolean;
}

const enc = encodeURIComponent;
const KEY = (rid: string) => `render-export:${rid}`;

/** POST /projects/{id}/renders. The export settings are remembered per render for "Try again". */
export async function startRender(projectId: string, exp?: ExportSettings): Promise<RenderStatus> {
  const r = await api.post<RenderStatus>(`/projects/${enc(projectId)}/renders`, exp ? { export: exp } : {});
  try {
    if (exp) sessionStorage.setItem(KEY(r.id), JSON.stringify(exp));
  } catch {
    /* storage full or disabled: "Try again" falls back to the saved doc's settings */
  }
  return r;
}

/** Settings a render was started with (this tab only), if known. */
export function exportOf(rid: string): ExportSettings | undefined {
  try {
    const raw = sessionStorage.getItem(KEY(rid));
    return raw ? (JSON.parse(raw) as ExportSettings) : undefined;
  } catch {
    return undefined;
  }
}

export const getRender = (rid: string, signal?: AbortSignal) =>
  api.get<RenderStatus>(`/renders/${enc(rid)}`, { signal });

export const downloadUrl = (rid: string) => `/api/renders/${enc(rid)}/download`;

/** POST /projects/{id}/preview → the frame at `t` as rendered (JPEG blob). */
export async function previewFrame(
  projectId: string,
  t: number,
  exp: ExportSettings,
  style: CaptionStyle,
  signal?: AbortSignal,
): Promise<Blob> {
  let res: Response;
  try {
    res = await fetch(`/api/projects/${enc(projectId)}/preview`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'image/jpeg', 'X-Req': '1' },
      body: JSON.stringify({ t: Math.max(0, t), export: exp, style }),
      credentials: 'same-origin',
      cache: 'no-store',
      signal,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e;
    throw new ApiError(0, 'network', 'Can’t reach the server. Check your connection, then try again.');
  }
  if (!res.ok) {
    const msg =
      res.status === 429
        ? 'Too many previews. Wait a moment, then try again.'
        : res.status === 409
          ? 'The video isn’t ready yet. Try again in a moment.'
          : 'Couldn’t make a preview. Try again.';
    throw new ApiError(res.status, `http_${res.status}`, msg);
  }
  return res.blob();
}

/** Plain-language message for a failed POST renders. */
export function renderError(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 402) return 'The monthly budget is used up, so rendering is paused until next month.';
    if (e.status === 409) return 'The video isn’t ready yet. Try again in a moment.';
    if (e.status === 422) return 'These export settings aren’t valid. Change them, then try again.';
    if (e.status === 0) return e.message;
  }
  return 'Couldn’t start the render. Try again.';
}
