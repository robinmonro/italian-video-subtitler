// Route registry. To add mock endpoints: create `routes/<area>.ts` exporting a default
// `Route[]`, then add one import + one spread line below.
import type { Route } from '../types.ts';
import auth from './auth.ts';
import costs from './costs.ts';
import editor from './editor.ts'; // before projects: its poster.jpg (real JPEG) wins
import exports from './exports.ts';
import projects from './projects.ts';

export const routes: Route[] = [
  ...auth,
  ...costs,
  ...editor,
  ...exports,
  ...projects,
];
