<script lang="ts">
  let { id }: { id: string } = $props();
  const stages = ['Uploading', 'Transcribing', 'Translating'];
</script>

<main class="page page-narrow">
  <h1>Processing</h1>
  <p class="muted">Video {id}. The editor opens automatically when ready.</p>
  <ol class="stages">
    {#each stages as stage (stage)}
      <li>{stage}</li>
    {/each}
  </ol>
  <p class="muted">About 1–2 minutes.</p>
</main>

<style>
  .stages {
    display: grid;
    gap: var(--space-2);
    padding-left: var(--space-5);
  }
</style>
