<script lang="ts">
  // The up/down arrows on the row being placed - Randomize's Watched rail and
  // Home's My List alike, so placing looks the same on both pages. Emits
  // `nudge` with -1 (up) or 1 (down). Hidden from the share image.
  import { createEventDispatcher } from 'svelte';

  const dispatch = createEventDispatcher<{ nudge: number }>();
</script>

<span class="flex flex-col gap-0.5 shrink-0" data-share-hide>
  <button class="btn btn-xs btn-square btn-outline btn-primary" aria-label="Move up" data-rank-up on:click|stopPropagation={() => dispatch('nudge', -1)}>&#9650;</button>
  <button class="btn btn-xs btn-square btn-outline btn-primary" aria-label="Move down" data-rank-down on:click|stopPropagation={() => dispatch('nudge', 1)}>&#9660;</button>
</span>
