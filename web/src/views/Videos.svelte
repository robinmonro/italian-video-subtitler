<main class="page">
  <h1>My videos</h1>
  <label class="btn btn-primary btn-block upload">
    Upload video
    <input class="visually-hidden" type="file" accept="video/*" />
  </label>
  <p class="muted">Up to 3 minutes. Videos are deleted 24 h after upload.</p>
  <ul class="cards" aria-label="Your videos">
    <li class="card">
      <div class="thumb" aria-hidden="true"></div>
      <div>
        <strong>Example video</strong>
        <p class="muted">Ready · expires in 14 h</p>
      </div>
    </li>
  </ul>
</main>

<style>
  .upload {
    min-height: 56px;
    margin-bottom: var(--space-2);
  }
  .cards {
    list-style: none;
    padding: 0;
    margin: var(--space-4) 0 0;
    display: grid;
    gap: var(--space-3);
  }
  .card {
    display: grid;
    grid-template-columns: 72px 1fr;
    gap: var(--space-3);
    align-items: center;
    padding: var(--space-3);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface);
  }
  .card p {
    margin: 0;
  }
  .thumb {
    aspect-ratio: 9 / 16;
    border-radius: var(--radius-sm);
    background: var(--surface-2);
  }
  @media (min-width: 768px) {
    .cards {
      grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
    }
  }
</style>
