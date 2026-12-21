<script lang="ts">
  // Month-to-date spend vs the monthly cap: "A$7 · 15%". Amber ≥ 80 %, red at 100 %.
  import { costs } from '../lib/costs.svelte';

  $effect(() => costs.start());

  const d = $derived(costs.data);
  const pct = $derived(d ? Math.min(Math.floor(d.pct), costs.blocked ? 100 : 99) : 0);
  const aud = (n: number) => `A$${n.toFixed(2)}`;
  const title = $derived(
    d
      ? `This month: hosting ${aud(d.hosting)}, transcription ${aud(d.transcription)}, ` +
          `translation ${aud(d.translation)} — ${aud(d.total)} of A$${d.cap_aud} cap` +
          (costs.blocked ? '. Cap reached: uploads are paused.' : '')
      : 'Loading costs…',
  );
</script>

<span class="pill {costs.level}" data-testid="cost-pill" data-level={costs.level} {title}>
  {#if d}
    <span class="visually-hidden">Spent this month:</span>
    A${Math.round(d.total)} · {pct}%
  {:else}
    <span class="visually-hidden">Loading costs</span>
    <span aria-hidden="true">A$– · –%</span>
  {/if}
</span>

<style>
  .pill {
    display: inline-flex;
    align-items: center;
    min-height: 32px;
    padding: 0 var(--space-3);
    border-radius: var(--radius-pill);
    font-size: var(--text-sm);
    font-variant-numeric: tabular-nums;
    background: var(--surface-2);
    white-space: nowrap;
  }
  .warn {
    background: var(--warn);
    color: var(--accent-contrast);
  }
  .over {
    background: var(--danger);
    color: var(--accent-contrast);
    font-weight: 600;
  }
</style>
