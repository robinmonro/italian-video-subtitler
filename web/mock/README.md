# Mock API

In-memory stand-in for the FastAPI backend so the SPA can be developed and E2E-tested alone.
Enabled only when `MOCK_API=1` (see `plugin.ts`, registered in `vite.config.ts`).

- `npm run dev:mock` — Vite dev server + mock (no CSP header: Vite's dev client injects `<style>`).
- `npm run preview:mock` — production build served with the §5 CSP + mock (what Playwright uses).

Behaviour: password `test` (`MOCK_PASSWORD`); sessions in memory, keyed by a plain `mock_sid`
cookie; 5 login attempts/min per session → 429; non-GET needs `X-Req: 1`.
Monthly cap: `MOCK_COST_PCT=100` makes uploads and renders fail with 402 `budget_reached`.
Captions: PUT checks `it` markup (422 `bad_markup`); `POST /api/_mock/projects/:id/captions/bump`
`{it?}` simulates a save from another device (next PUT → 409). Offline: `page.route(...).abort()`.

Adding endpoints: create `routes/<area>.ts` with `export default [...] satisfies Route[]`
(see `types.ts`), then add it to `routes/index.ts` (import with the `.ts` extension).
