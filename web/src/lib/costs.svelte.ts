// Month-to-date spend (GET /api/costs), refreshed every 60 s while the page is visible.
// Other views read `costs.blocked` (cap reached → uploads/renders disabled).
import { api } from './api';

export interface Costs {
  month: string;
  cap_aud: number;
  hosting: number;
  transcription: number;
  translation: number;
  total: number;
  pct: number;
  blocked: boolean;
  as_of: string;
}

const REFRESH_MS = 60_000;

class CostStore {
  data = $state<Costs | null>(null);
  blocked = $derived(this.data ? this.data.blocked || this.data.pct >= 100 : false);
  level = $derived<'ok' | 'warn' | 'over'>(
    this.blocked ? 'over' : (this.data?.pct ?? 0) >= 80 ? 'warn' : 'ok',
  );

  #users = 0;
  #timer: ReturnType<typeof setInterval> | undefined;

  async refresh() {
    try {
      this.data = await api.get<Costs>('/costs');
    } catch {
      /* keep the last value; 401 is handled by the api layer */
    }
  }

  /** Start polling (ref-counted). Returns the stop function — use as an $effect cleanup. */
  start(): () => void {
    if (this.#users++ === 0) {
      document.addEventListener('visibilitychange', this.#onVisibility);
      this.#onVisibility();
    }
    return () => {
      if (--this.#users > 0) return;
      document.removeEventListener('visibilitychange', this.#onVisibility);
      clearInterval(this.#timer);
      this.#timer = undefined;
    };
  }

  #onVisibility = () => {
    clearInterval(this.#timer);
    this.#timer = undefined;
    if (document.hidden) return;
    void this.refresh();
    this.#timer = setInterval(() => void this.refresh(), REFRESH_MS);
  };
}

export const costs = new CostStore();
