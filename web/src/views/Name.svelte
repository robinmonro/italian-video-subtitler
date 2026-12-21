<script lang="ts">
  import { onMount } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import Logo from '../components/Logo.svelte';
  import { ApiError } from '../lib/api';
  import { NAME_MAX, session } from '../lib/session.svelte';

  // First run (no name yet): no header, so this screen shows the logomark. Renaming from the
  // account menu keeps the header. Read once: the name is set just before we navigate away.
  const firstRun = !session.name;

  let name = $state(session.suggestedName);
  let error = $state('');
  let busy = $state(false);
  let slow = $state(false); // "Saving…" only if the save takes a while (no label flash)
  let input = $state<HTMLInputElement>();

  const trimmed = $derived(name.trim());
  const valid = $derived(trimmed.length >= 1 && trimmed.length <= NAME_MAX);

  // Focus the field on desktop only: on phones the keyboard would cover the screen at once.
  onMount(() => {
    if (matchMedia('(pointer: fine)').matches) input?.focus();
  });

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    if (busy) return;
    if (!valid) {
      error = trimmed ? `Use up to ${NAME_MAX} characters.` : 'Enter a name.';
      input?.focus();
      return;
    }
    busy = true;
    error = '';
    const timer = setTimeout(() => (slow = true), 400);
    try {
      await session.setName(trimmed);
      session.continue();
    } catch (err) {
      if (err instanceof ApiError && err.status === 0) error = err.message;
      else if (err instanceof ApiError && err.status === 422) error = `Use 1–${NAME_MAX} characters.`;
      else error = 'Couldn’t save your name. Try again.';
    } finally {
      clearTimeout(timer);
      busy = false;
      slow = false;
    }
  }
</script>

<main class={['page auth', { 'first-run': firstRun }]}>
  <div class="col">
    {#if firstRun}<Logo size={40} />{/if}
    <h1>What’s your name?</h1>
    <p class="muted lede">Your videos are listed under this name. It’s remembered on this device.</p>
    <form onsubmit={submit} novalidate>
      <div class="field">
        <label for="dn">Display name</label>
        <input
          id="dn"
          type="text"
          autocomplete="nickname"
          autocapitalize="words"
          spellcheck="false"
          maxlength={NAME_MAX}
          required
          bind:value={name}
          bind:this={input}
          oninput={() => (error = '')}
          aria-invalid={error ? 'true' : undefined}
          aria-describedby={error ? 'dn-err' : undefined}
        />
        {#if error}
          <p id="dn-err" class="error" role="alert"><Icon name="alert-circle" size={16} />{error}</p>
        {/if}
      </div>
      <button class="btn btn-primary btn-block" type="submit" disabled={busy}>
        {slow ? 'Saving…' : 'Continue'}
      </button>
    </form>
  </div>
</main>

<style>
  /* Compact column at about a third of the screen height (rows 1fr : auto : 2fr). */
  .auth {
    display: grid;
    grid-template-rows: 1fr auto 2fr;
    min-height: calc(100dvh - var(--header-h));
  }
  .auth.first-run {
    min-height: 100dvh;
  }
  .col {
    grid-row: 2;
    width: 100%;
    max-width: 22rem;
    margin-inline: auto;
  }
  h1 {
    margin: 0 0 var(--space-1);
  }
  .first-run h1 {
    margin-top: var(--space-4);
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
