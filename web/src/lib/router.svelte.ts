// Tiny hash router. Routes are matched in order; unknown hashes redirect to #/videos.
// Navigations between views run as a view transition (P5.1) where the browser supports it.
import { tick } from 'svelte';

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

/** Called as a route is about to show: starts loading its view and resolves (never rejects)
 *  once it can render (see App.svelte); a view that fails to load shows its own error. */
export type Prepare = (route: Route) => Promise<void> | void;

// View transitions (P5.1): views in flow order. Moving right in this list slides forward,
// left slides back (sign-in and the name screen come before all of them). Changes within one
// view (another clip in the editor, a new render) don't animate.
const FLOW: Route['name'][] = ['videos', 'processing', 'editor', 'export'];
/** Longest the old view stays frozen while a lazy view loads; after that the new view's own
 *  loading state is shown and the transition goes ahead with it. */
const LOAD_WAIT_MS = 300;

class Router {
  route = $state<Route>({ name: 'videos' });
  /** Current hash path, e.g. "/v/abc". */
  path = $state('/videos');
  #guard: Guard = () => null;
  #prepare: Prepare = () => {};
  /** The route most recently asked for (it may still be waiting for its transition). */
  #target: Route['name'] = 'videos';
  #seq = 0;
  #titled = '';
  /** View transitions not yet finished. */
  #running = 0;

  constructor() {
    if (typeof window === 'undefined') return;
    window.addEventListener('hashchange', (e) =>
      // Skip ours when the browser already animated the change (e.g. the iOS swipe back).
      this.#apply(location.hash, !(e as HashChangeEvent & { hasUAVisualTransition?: boolean }).hasUAVisualTransition),
    );
    this.#apply(location.hash, false);
  }

  /** `animate`: a navigation (link, back/forward, go()); re-checks after sign-in/out and the
   *  first load don't animate. */
  #apply(hash: string, animate: boolean) {
    const r = parse(hash);
    if (!r) return this.#go('/videos', true, animate);
    const path = hash.replace(/^#/, '');
    const redirect = this.#guard(r, path);
    if (redirect && redirect !== path) return this.#go(redirect, true, animate);

    const from = this.#target;
    this.#target = r.name;
    const seq = ++this.#seq;
    const ready = this.#prepare(r);
    const set = () => {
      if (seq !== this.#seq) return; // a later navigation won
      // Only on an actual change: a re-check must not undo a view's own, more specific title.
      if (path !== this.#titled) document.title = docTitle(TITLES[r.name]);
      this.#titled = path;
      this.route = r;
      this.path = path;
    };
    if (
      !animate ||
      from === r.name ||
      !document.startViewTransition ||
      document.hidden ||
      matchMedia('(prefers-reduced-motion: reduce)').matches
    )
      return set();

    // Direction for the CSS in App.svelte (html[data-nav]); cleared when the transition ends.
    const html = document.documentElement;
    html.dataset.nav = FLOW.indexOf(r.name) > FLOW.indexOf(from) ? 'forward' : 'back';
    this.#running++;
    const t = document.startViewTransition(async () => {
      set();
      // Wait for a lazy view to mount, but never hold the frozen old view for long.
      await Promise.race([ready, new Promise((ok) => setTimeout(ok, LOAD_WAIT_MS))]);
      await tick();
    });
    // A skipped transition (another navigation, hidden tab) rejects `ready`: not an error.
    // (`finished` and `updateCallbackDone` only reject if the callback above throws.)
    t.ready.catch(() => {});
    t.finished.then(() => {
      if (--this.#running === 0) delete html.dataset.nav;
    });
  }

  /** Install the auth guard (see session.svelte.ts) and re-check the current route. */
  setGuard(guard: Guard) {
    this.#guard = guard;
    this.recheck();
  }

  /** Install the view loader (App.svelte); it also runs for the current route. */
  setPrepare(prepare: Prepare) {
    this.#prepare = prepare;
    void prepare(this.route);
  }

  /** Re-run the guard, e.g. after signing in or out. */
  recheck() {
    if (typeof window !== 'undefined') this.#apply(location.hash, false);
  }

  /** Navigate to a path such as "/v/abc". `replace` avoids a history entry. */
  go(path: string, replace = false) {
    this.#go(path, replace, true);
  }

  #go(path: string, replace: boolean, animate: boolean) {
    const hash = `#${path}`;
    if (replace) {
      history.replaceState(null, '', hash);
      this.#apply(hash, animate);
    } else if (location.hash === hash) {
      this.#apply(hash, animate);
    } else location.hash = hash; // → hashchange → #apply(…, true)
  }
}

export const router = new Router();
