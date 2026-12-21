<script lang="ts">
  // Placeholder: month-to-date spend vs cap. Real data comes from GET /api/cost (later step).
  interface Props {
    spent?: number; // A$
    cap?: number; // A$
  }
  let { spent = 0, cap = 50 }: Props = $props();

  const pct = $derived(cap > 0 ? Math.round((spent / cap) * 100) : 0);
  const level = $derived(pct >= 100 ? 'over' : pct >= 80 ? 'warn' : 'ok');
</script>

<span class="pill {level}" title="Spent this month (hosting + transcription + translation)">
  <span class="visually-hidden">Month-to-date cost:</span>
  A${spent.toFixed(0)} · {pct}%
</span>

<style>
  .pill {
    display: inline-flex;
    align-items: center;
    min-height: var(--target-min);
    padding: 0 var(--space-3);
    border-radius: var(--radius-pill);
    font-size: var(--text-sm);
    font-variant-numeric: tabular-nums;
    background: var(--surface-2);
    white-space: nowrap;
  }
  .warn {
    background: var(--warn);
    color: #fff;
  }
  .over {
    background: var(--danger);
    color: #fff;
  }
</style>
