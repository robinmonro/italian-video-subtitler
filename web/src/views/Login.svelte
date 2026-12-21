<script lang="ts">
  import { ApiError } from '../lib/api';
  import { session } from '../lib/session.svelte';

  let password = $state('');
  let error = $state('');
  let busy = $state(false);
  let input = $state<HTMLInputElement>();

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    if (busy || !password) return;
    busy = true;
    error = '';
    try {
      await session.login(password);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) error = 'Wrong password. Try again.';
      else if (err instanceof ApiError && err.status === 429)
        error = 'Too many attempts. Wait a minute, then try again.';
      else if (err instanceof ApiError && err.status === 0) error = err.message;
      else error = 'Something went wrong. Please try again.';
      password = '';
      input?.focus();
    } finally {
      busy = false;
    }
  }
</script>

<main class="page page-narrow">
  <h1>Sign in</h1>
  <form onsubmit={submit} novalidate>
    <input type="text" name="username" autocomplete="username" value="friends" hidden readonly />
    <div class="field">
      <label for="pw">Password</label>
      <input
        id="pw"
        type="password"
        autocomplete="current-password"
        required
        bind:value={password}
        bind:this={input}
        aria-invalid={error ? 'true' : undefined}
        aria-describedby={error ? 'pw-err' : undefined}
      />
    </div>
    {#if error}
      <p id="pw-err" class="error" role="alert">{error}</p>
    {/if}
    <button class="btn btn-primary btn-block" type="submit" disabled={busy || !password}>
      {busy ? 'Checking…' : 'Continue'}
    </button>
  </form>
</main>

<style>
  .error {
    color: var(--danger);
    font-weight: 600;
  }
</style>
