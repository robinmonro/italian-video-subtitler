// POST /api/login, POST /api/logout, GET/PUT /api/me
import { env } from '../env.ts';
import { fail, type Route } from '../types.ts';

const PASSWORD = env('MOCK_PASSWORD') ?? 'test';
const MAX_ATTEMPTS = 5; // per minute, like the real backend (per IP there; per session here)
const WINDOW_MS = 60_000;

const routes: Route[] = [
  {
    method: 'POST',
    path: '/api/login',
    public: true,
    async handle({ session, json }) {
      const now = Date.now();
      session.attempts = session.attempts.filter((t) => now - t < WINDOW_MS);
      if (session.attempts.length >= MAX_ATTEMPTS) {
        return {
          ...fail(429, 'Too many attempts. Try again in a minute.', 'rate_limited'),
          headers: { 'Retry-After': '60' },
        };
      }
      session.attempts.push(now);
      const body = await json<{ password?: unknown }>();
      if (typeof body?.password !== 'string' || body.password !== PASSWORD) {
        return fail(401, 'Wrong password.', 'bad_password');
      }
      session.authed = true;
      return { status: 204 };
    },
  },
  {
    method: 'POST',
    path: '/api/logout',
    public: true,
    handle({ session }) {
      session.authed = false;
      session.name = null;
      return { status: 204 };
    },
  },
  {
    method: 'GET',
    path: '/api/me',
    public: true, // like the real backend: 200 {authenticated: false} when signed out
    handle({ session }) {
      return { body: { authenticated: session.authed, name: session.authed ? session.name : null } };
    },
  },
  {
    method: 'PUT',
    path: '/api/me',
    async handle({ session, json }) {
      const body = await json<{ name?: unknown }>();
      const name = typeof body?.name === 'string' ? body.name.trim() : '';
      if (name.length < 1 || name.length > 30) {
        return fail(422, 'Name must be 1–30 characters.', 'invalid_name');
      }
      session.name = name;
      return { body: { authenticated: true, name } };
    },
  },
];

export default routes;
