<script lang="ts">
  // 409 on save: "keep mine / take theirs". A modal Sheet that can't be dismissed (no close
  // button; Escape, backdrop and drag do nothing; a forced close reopens): a choice is required.
  // Focus starts on the title, not on "Take theirs" (which drops the user's own edits).
  import type { Autosave } from '../lib/autosave.svelte';
  import Sheet from './Sheet.svelte';

  let { autosave }: { autosave: Autosave } = $props();

  const open = $derived(autosave.status === 'conflict');
</script>

<Sheet
  title="This video was changed elsewhere"
  titleId="conflict-title"
  describedby="conflict-desc"
  testid="conflict-dialog"
  {open}
  dismissible={false}
>
  <p id="conflict-desc">
    The captions were saved from another tab or device since you opened them. Keep your version
    (it replaces theirs), or take theirs (your recent changes here are dropped and undo is cleared).
  </p>

  {#snippet footer()}
    <div class="choices">
      <button class="btn" type="button" onclick={() => autosave.takeTheirs()}>Take theirs</button>
      <button class="btn btn-primary" type="button" onclick={() => autosave.keepMine()}>Keep mine</button>
    </div>
  {/snippet}
</Sheet>

<style>
  p {
    margin: 0;
    color: var(--text-muted);
  }
  .choices {
    display: flex;
    gap: var(--space-3);
  }
  .choices .btn {
    flex: 1 1 0;
  }
  @media (min-width: 768px) {
    .choices {
      justify-content: flex-end;
    }
    .choices .btn {
      flex: none;
    }
  }
</style>
