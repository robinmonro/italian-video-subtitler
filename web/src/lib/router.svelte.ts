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

function parse(hash: string): Route | null {
  const path = hash.replace(/^#/, '') || '/';
  for (const [re, make] of table) {
    const m = path.match(re);
    if (m) return make(m);
  }
  return null;
}

class Router {
  route = $state<Route>({ name: 'videos' });

  constructor() {
    if (typeof window === 'undefined') return;
    const sync = () => {
      const r = parse(location.hash);
      if (r) this.route = r;
      else this.go('/videos', true);
    };
    window.addEventListener('hashchange', sync);
    sync();
  }

  /** Navigate to a path such as "/v/abc". `replace` avoids a history entry. */
  go(path: string, replace = false) {
    const hash = `#${path}`;
    if (location.hash === hash) return;
    if (replace) {
      history.replaceState(null, '', hash);
      const r = parse(hash);
      if (r) this.route = r;
    } else location.hash = hash;
  }
}

export const router = new Router();
