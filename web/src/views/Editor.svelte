<script lang="ts">
  let { id }: { id: string } = $props();
</script>

<main class="page">
  <h1 class="visually-hidden">Edit captions</h1>
  <div class="split">
    <section class="sticky" aria-label="Video">
      <!-- svelte-ignore a11y_media_has_caption -->
      <video class="player" playsinline controls preload="metadata"></video>
      <p class="muted">Video {id}</p>
    </section>
    <section aria-label="Captions">
      <ol class="blocks">
        <li class="block"><span class="chip">A</span> 0:10.1 Ciao a tutti<br /><span class="muted">Hi everyone</span></li>
      </ol>
      <div class="actions">
        <button class="btn" type="button">Speakers</button>
        <a class="btn btn-primary" href="#/v/{id}/export/new">Export ▸</a>
      </div>
    </section>
  </div>
</main>

<style>
  .player {
    width: 100%;
    max-height: 60vh;
    background: #000;
    border-radius: var(--radius-md);
  }
  .blocks {
    list-style: none;
    padding: 0;
    margin: 0 0 var(--space-4);
  }
  .block {
    padding: var(--space-3);
    border-bottom: 1px solid var(--border);
  }
  .chip {
    display: inline-grid;
    place-items: center;
    width: 28px;
    height: 28px;
    border-radius: var(--radius-pill);
    background: var(--spk-1);
    color: #fff;
    font-weight: 700;
    font-size: var(--text-sm);
  }
  .actions {
    display: flex;
    justify-content: space-between;
    gap: var(--space-3);
  }
</style>
