// Route registry. To add mock endpoints: create `routes/<area>.ts` exporting a default
// `Route[]`, then add one import + one spread line below.
import type { Route } from '../types.ts';
import auth from './auth.ts';
import costs from './costs.ts';

export const routes: Route[] = [
  ...auth,
  ...costs,
];
