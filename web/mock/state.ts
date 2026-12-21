// In-memory mock state. Sessions are keyed by a plain `mock_sid` cookie (not the real
// `__Host-sid`, which needs HTTPS) so parallel Playwright browser contexts stay isolated.
import type { MockReq, MockRes, Session } from './types.ts';

const COOKIE = 'mock_sid';
const sessions = new Map<string, Session>();

function readCookie(req: MockReq, name: string): string | undefined {
  const raw = req.headers.cookie;
  const header = Array.isArray(raw) ? raw.join('; ') : (raw ?? '');
  for (const part of header.split(';')) {
    const [k, ...v] = part.trim().split('=');
    if (k === name) return v.join('=');
  }
  return undefined;
}

/** Find the caller's session, creating one (and setting the cookie) if needed. */
export function sessionFor(req: MockReq, res: MockRes): Session {
  const sid = readCookie(req, COOKIE);
  const existing = sid ? sessions.get(sid) : undefined;
  if (existing) return existing;
  const s: Session = { id: crypto.randomUUID(), authed: false, name: null, attempts: [] };
  sessions.set(s.id, s);
  res.setHeader('Set-Cookie', `${COOKIE}=${s.id}; Path=/; HttpOnly; SameSite=Lax`);
  return s;
}
