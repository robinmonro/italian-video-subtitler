// Tiny hash router. Routes are matched in order; unknown hashes redirect to #/videos.
export type Route =
  | { name: 'login' }
  | { name: 'name' }
  | { name: 'videos' }
  | { name: 'processing'; id: string }
  | { name: 'editor'; id: string }
  | { name: 'export'; id: string; rid: string };

const SEG = '([A-Za-z0-9_-]{1,64})';
const table: [RegExp, (m: RegExpMatchArray) => Route][] = [
  [/^\/login$/, () => ({ name: 'login' })],
  [/^\/name$/, () => ({ name: 'name' })],
  [/^\/videos$/, () => ({ name: 'videos' })],
  [new RegExp(`^/v/${SEG}/processing$`), (m) => ({ name: 'processing', id: m[1] })],
  [new RegExp(`^/v/${SEG}/export/${SEG}$`), (m) => ({ name: 'export', id: m[1], rid: m[2] })],
  [new RegExp(`^/v/${SEG}$`), (m) => ({ name: 'editor', id: m[1] })],
];

const APP = 'Italian Subtitler';

/** "Label · Italian Subtitler". Views that know more (e.g. the clip name) can set
 *  `document.title = docTitle('Editing clip.mp4')` themselves; the router sets the generic one. */
export function docTitle(label?: string): string {
  return label ? `${label} · ${APP}` : APP;
}

const TITLES: Record<Route['name'], string> = {
  login: 'Sign in',
  name: 'Your name',
  videos: 'My videos',
  processing: 'Processing',
  editor: 'Editor',
  export: 'Export',
};

function parse(hash: string): Route | null {
  const path = hash.replace(/^#/, '') || '/';
  for (const [re, make] of table) {
    const m = path.match(re);
    if (m) return make(m);
  }
  return null;
}

/** Returns a path to redirect to, or null to allow the route. */
export type Guard = (route: Route, path: string) => string | null;

class Router {
  route = $state<Route>({ name: 'videos' });
  /** Current hash path, e.g. "/v/abc". */
  path = $state('/videos');
  #guard: Guard = () => null;

  constructor() {
    if (typeof window === 'undefined') return;
    window.addEventListener('hashchange', () => this.#apply(location.hash));
    this.#apply(location.hash);
  }

  #apply(hash: string) {
    const r = parse(hash);
    if (!r) return this.go('/videos', true);
    const path = hash.replace(/^#/, '');
    const redirect = this.#guard(r, path);
    if (redirect && redirect !== path) return this.go(redirect, true);
    this.route = r;
    this.path = path;
    document.title = docTitle(TITLES[r.name]);
  }

  /** Install the auth guard (see session.svelte.ts) and re-check the current route. */
  setGuard(guard: Guard) {
    this.#guard = guard;
    this.recheck();
  }

  /** Re-run the guard, e.g. after signing in or out. */
  recheck() {
    if (typeof window !== 'undefined') this.#apply(location.hash);
  }

  /** Navigate to a path such as "/v/abc". `replace` avoids a history entry. */
  go(path: string, replace = false) {
    const hash = `#${path}`;
    if (replace) {
      history.replaceState(null, '', hash);
      this.#apply(hash);
    } else if (location.hash === hash) {
      this.#apply(hash);
    } else location.hash = hash;
  }
}

export const router = new Router();
