<script lang="ts">
  // Other users' nicknames for one show: one row per user, their rank for it
  // beside the name. Randomize's pane and Home's pop-up draw the same rows.
  import type { Nickname } from '../lib/nicknames';

  export let rows: Nickname[] = [];
  /** The one row shown when there are none; empty shows nothing. */
  export let emptyText = '';
</script>

<ul {...$$restProps} class="flex flex-col gap-1 {$$restProps.class ?? ''}">
  {#each rows as n}
    <li class="rounded bg-base-200 px-2 py-1" data-nickname-row={n.userName}>
      <div class="flex items-baseline justify-between gap-2">
        <span class="font-medium truncate">{n.userName}</span>
        {#if n.rank != null}<span class="text-xs opacity-60 shrink-0">#{n.rank}</span>{/if}
      </div>
      {#if n.nickname}<div class="break-words leading-snug">{n.nickname}</div>{/if}
    </li>
  {:else}
    {#if emptyText}<li class="italic opacity-60">{emptyText}</li>{/if}
  {/each}
</ul>
