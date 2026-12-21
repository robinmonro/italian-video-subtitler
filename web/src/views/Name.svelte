<script lang="ts">
  import { ApiError } from '../lib/api';
  import { NAME_MAX, session } from '../lib/session.svelte';

  let name = $state(session.suggestedName);
  let error = $state('');
  let busy = $state(false);

  const trimmed = $derived(name.trim());
  const valid = $derived(trimmed.length >= 1 && trimmed.length <= NAME_MAX);

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    if (busy) return;
    if (!valid) {
      error = `Enter 1–${NAME_MAX} characters.`;
      return;
    }
    busy = true;
    error = '';
    try {
      await session.setName(trimmed);
      session.continue();
    } catch (err) {
      error =
        err instanceof ApiError && err.status !== 500 ? err.message : 'Could not save. Please try again.';
    } finally {
      busy = false;
    }
  }
</script>

<main class="page page-narrow">
  <h1>What's your name?</h1>
  <p class="muted">Your videos are listed under this name. It's remembered on this device.</p>
  <form onsubmit={submit} novalidate>
    <div class="field">
      <label for="dn">Display name</label>
      <!-- svelte-ignore a11y_autofocus -->
      <input
        id="dn"
        type="text"
        autocomplete="nickname"
        autocapitalize="words"
        maxlength={NAME_MAX}
        required
        autofocus
        bind:value={name}
        aria-invalid={error ? 'true' : undefined}
        aria-describedby={error ? 'dn-err' : undefined}
      />
    </div>
    {#if error}
      <p id="dn-err" class="error" role="alert">{error}</p>
    {/if}
    <button class="btn btn-primary btn-block" type="submit" disabled={busy || !valid}>
      {busy ? 'Saving…' : 'Continue'}
    </button>
  </form>
</main>

<style>
  .error {
    color: var(--danger);
    font-weight: 600;
  }
</style>
