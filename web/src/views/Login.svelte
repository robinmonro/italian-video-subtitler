<script lang="ts">
  import { onMount } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import Logo from '../components/Logo.svelte';
  import { ApiError } from '../lib/api';
  import { session } from '../lib/session.svelte';

  let password = $state('');
  let error = $state('');
  let busy = $state(false);
  let slow = $state(false); // "Checking…" only if the answer takes a while (no label flash)
  let input = $state<HTMLInputElement>();

  // Focus the field on desktop only: on phones the keyboard would cover the screen at once.
  onMount(() => {
    if (matchMedia('(pointer: fine)').matches) input?.focus();
  });

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    if (busy) return;
    if (!password) {
      error = 'Enter the password.';
      input?.focus();
      return;
    }
    busy = true;
    error = '';
    const timer = setTimeout(() => (slow = true), 400);
    try {
      await session.login(password);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) error = 'Wrong password. Try again.';
      else if (err instanceof ApiError && err.status === 429)
        error = 'Too many attempts. Wait a minute, then try again.';
      else if (err instanceof ApiError && err.status === 0) error = err.message;
      else error = 'Couldn’t sign in. Try again in a moment.';
      password = '';
      input?.focus();
    } finally {
      clearTimeout(timer);
      busy = false;
      slow = false;
    }
  }
</script>

<main class="page auth">
  <div class="col">
    <Logo size={40} />
    <h1>Italian Subtitler</h1>
    <p class="muted lede">Burn Italian and English captions into your videos.</p>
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
          oninput={() => (error = '')}
          aria-invalid={error ? 'true' : undefined}
          aria-describedby={error ? 'pw-err' : undefined}
        />
        {#if error}
          <p id="pw-err" class="error" role="alert"><Icon name="alert-circle" size={16} />{error}</p>
        {/if}
      </div>
      <button class="btn btn-primary btn-block" type="submit" disabled={busy}>
        {slow ? 'Checking…' : 'Continue'}
      </button>
    </form>
  </div>
</main>

<style>
  /* Compact column at about a third of the screen height (rows 1fr : auto : 2fr). */
  .auth {
    display: grid;
    grid-template-rows: 1fr auto 2fr;
    min-height: 100dvh;
  }
  .col {
    grid-row: 2;
    width: 100%;
    max-width: 22rem;
    margin-inline: auto;
  }
  h1 {
    margin: var(--space-4) 0 var(--space-1);
  }
  .lede {
    margin-bottom: var(--space-5);
  }
  .field input[aria-invalid='true'] {
    border-color: var(--danger);
  }
  .error {
    display: flex;
    align-items: flex-start;
    gap: var(--space-1);
    margin: var(--space-1) 0 0;
    color: var(--danger);
    font-size: var(--text-sm);
    font-weight: 500;
  }
  .error :global(.icon) {
    margin-top: 0.125rem; /* centre on the first line */
  }
</style>
