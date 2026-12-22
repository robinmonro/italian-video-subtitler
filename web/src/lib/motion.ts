// Motion helpers for JS/Svelte transitions (docs/FRONTEND_GUIDE.md §2 Motion).

/** A motion duration token from app.css in ms (e.g. ms('--dur', 200)); reduced motion shortens
 *  the tokens there, so a transition built on this follows it. `fallback` if the token is unset. */
export function ms(name: string, fallback: number): number {
  const v = parseFloat(getComputedStyle(document.documentElement).getPropertyValue(name));
  return Number.isFinite(v) ? v : fallback;
}
