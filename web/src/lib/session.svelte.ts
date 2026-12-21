// Signed-in state + display name, and the router's auth guard:
//   signed out            → #/login   (the requested path is restored after sign-in)
//   signed in, no name    → #/name
//   signed in, named      → #/login is skipped; #/name stays reachable to rename
import { ApiError, api, setUnauthorizedHandler } from './api';
import { router, type Route } from './router.svelte';

const NAME_KEY = 'subtitler.name';
export const NAME_MAX = 30;

interface Me {
  /** The backend answers GET /api/me with 200 `{authenticated: false}` when signed out. */
  authenticated?: boolean;
  name: string | null;
}

function storedName(): string | null {
  try {
    const n = localStorage.getItem(NAME_KEY)?.trim() ?? '';
    return n.length >= 1 && n.length <= NAME_MAX ? n : null;
  } catch {
    return null; // storage disabled (private mode etc.)
  }
}

class Session {
  status = $state<'unknown' | 'anon' | 'authed' | 'error'>('unknown');
  name = $state<string | null>(null);
  #returnTo: string | null = null;

  constructor() {
    setUnauthorizedHandler(() => this.#signedOut());
    router.setGuard((r, path) => this.#guard(r, path));
  }

  /** Name to prefill on the name screen. */
  get suggestedName(): string {
    return this.name ?? storedName() ?? '';
  }

  /** GET /api/me. A 401 lands in #signedOut via the api handler. */
  async load() {
    try {
      const me = await api.get<Me>('/me');
      if (me.authenticated === false) {
        this.#signedOut();
        return;
      }
      this.name = me.name;
      this.status = 'authed';
      // A new session after logout has no name: restore the one remembered on this device.
      const remembered = storedName();
      if (!this.name && remembered) await this.setName(remembered).catch(() => {});
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 401)) this.status = 'error';
    }
    router.recheck();
  }

  async login(password: string) {
    await api.post('/login', { password });
    await this.load();
  }

  async setName(name: string) {
    const me = await api.put<Me>('/me', { name: name.trim() });
    this.name = me.name;
    try {
      if (me.name) localStorage.setItem(NAME_KEY, me.name);
    } catch {
      /* storage disabled */
    }
  }

  async logout() {
    try {
      await api.post('/logout');
    } finally {
      this.#signedOut();
    }
  }

  /** Where to go once signed in and named. */
  continue() {
    const to = this.#returnTo ?? '/videos';
    this.#returnTo = null;
    router.go(to, true);
  }

  #signedOut() {
    this.status = 'anon';
    this.name = null;
    router.recheck();
  }

  #guard(r: Route, path: string): string | null {
    if (this.status === 'unknown' || this.status === 'error') return null; // App shows a placeholder
    if (this.status === 'anon') {
      if (r.name === 'login') return null;
      if (r.name !== 'name') this.#returnTo = path;
      return '/login';
    }
    if (!this.name) return r.name === 'name' ? null : '/name';
    if (r.name === 'login') {
      const to = this.#returnTo ?? '/videos';
      this.#returnTo = null;
      return to;
    }
    return null;
  }
}

export const session = new Session();
