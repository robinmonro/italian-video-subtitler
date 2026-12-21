// GET /api/costs — month-to-date spend.
// The percentage can be forced with `?pct=80` (tests rewrite the SPA's request) or
// `MOCK_COST_PCT=80`; the cap with `MOCK_CAP_AUD` (default 50).
import { env } from '../env.ts';
import type { Route } from '../types.ts';

function num(v: string | null | undefined, fallback: number): number {
  const n = v == null || v === '' ? NaN : Number(v);
  return Number.isFinite(n) && n >= 0 ? n : fallback;
}

const round2 = (n: number) => Math.round(n * 100) / 100;

const routes: Route[] = [
  {
    method: 'GET',
    path: '/api/costs',
    handle({ query }) {
      const cap = num(env('MOCK_CAP_AUD'), 50);
      const pct = num(query.get('pct'), num(env('MOCK_COST_PCT'), 15));
      const total = round2((cap * pct) / 100);
      const now = new Date();
      return {
        body: {
          month: now.toISOString().slice(0, 7),
          cap_aud: cap,
          hosting: round2(total * 0.5),
          transcription: round2(total * 0.3),
          translation: round2(total - round2(total * 0.5) - round2(total * 0.3)),
          total,
          pct,
          blocked: pct >= 100,
          as_of: now.toISOString(),
        },
      };
    },
  },
];

export default routes;
