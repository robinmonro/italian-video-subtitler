<script lang="ts">
  let { id, rid }: { id: string; rid: string } = $props();
</script>

<main class="page page-narrow">
  <a class="btn" href="#/v/{id}">‹ Back to editor</a>
  <h1>Export</h1>
  <p class="muted">Render {rid}</p>
  <progress class="bar" max="100" value="0">0%</progress>
  <div class="actions">
    <button class="btn btn-primary btn-block" type="button" disabled>Download</button>
    <button class="btn btn-block" type="button" disabled>Share</button>
  </div>
</main>

<style>
  .bar {
    width: 100%;
    height: 12px;
    margin: var(--space-4) 0;
  }
  .actions {
    display: grid;
    gap: var(--space-3);
  }
</style>
