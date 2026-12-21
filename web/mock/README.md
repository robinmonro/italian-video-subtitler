# Mock API

In-memory stand-in for the FastAPI backend so the SPA can be developed and E2E-tested alone.
Enabled only when `MOCK_API=1` (see `plugin.ts`, registered in `vite.config.ts`).

- `npm run dev:mock` — Vite dev server + mock (no CSP header: Vite's dev client injects `<style>`).
- `npm run preview:mock` — production build served with the §5 CSP + mock (what Playwright uses).

Behaviour: password `test` (`MOCK_PASSWORD`); sessions in memory, keyed by a plain `mock_sid`
cookie; 5 login attempts/min per session → 429; non-GET needs `X-Req: 1`.
Project `demo` (the E2E suite's editor id) always exists as a ready clip titled `ciao-roma`; it
is not listed by GET /api/projects, so the videos list starts empty.
Monthly cap: `MOCK_COST_PCT=100` makes uploads and renders fail with 402 `budget_reached`.
Captions: PUT checks `it` markup (422 `bad_markup`); `POST /api/_mock/projects/:id/captions/bump`
`{it?}` simulates a save from another device (next PUT → 409). Offline: `page.route(...).abort()`,
or `context.setOffline(true)` before an edit (offline banner).

Stress fixtures and switches (used by the `stress` group of `npm run shots`; none change the
default behaviour the E2E suite relies on):
- Caption docs by project id (`fixtures/docs.ts`): `stress` = 60 blocks, 6 speakers (all palette
  colours, long names), long 2–3-line Italian lines with correction markup, some empty EN lines,
  ends at 2:54; `single` = 1 block, 1 speaker. Every other id (incl. `demo`) gets the 4-block
  `captions.json`. All ids share the 10 s `proxy.mp4`, so `stress` blocks after 0:10 lie past the
  end of the media (seeking there clamps to 0:10).
- `POST /api/_mock/seed` `{set: 'many'}` replaces the session's projects with 9 cards: uploading,
  queued, transcribing (80-char title), translating, ready `stress` (80-char title) + `single`,
  failed retryable, failed final with no title, ready expiring in 20 min. List order is fixed.
- Upload refusals: `?refuse=402|507` on POST /api/uploads; over-3-minute videos
  (`e2e/.media/long.mp4`) are refused in the browser. Render failure: `X-Mock-Fail: render`
  (or `?fail=1`) on POST renders. A gone export: `#/v/demo/export/nope`.

Adding endpoints: create `routes/<area>.ts` with `export default [...] satisfies Route[]`
(see `types.ts`), then add it to `routes/index.ts` (import with the `.ts` extension).
