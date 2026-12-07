<script context="module" lang="ts">
  /** One per admin page. */
  export type AdminTab = 'connection' | 'matching' | 'sonarr' | 'subtitles' | 'users' | 'status';
</script>

<script lang="ts">
  /**
   * Tab strip shared by the admin pages. Tabs navigate with `navigate()`, not
   * an `<a href>` - see lib/navigate.ts.
   */
  import { navigate } from '../lib/navigate';

  export let current: AdminTab;

  const TABS: { key: AdminTab; label: string; path: string }[] = [
    { key: 'connection', label: 'Connection', path: '/admin' },
    { key: 'matching', label: 'Matching', path: '/admin/matching' },
    // Matching answers "which series is this" (identity, permanent); Sonarr
    // answers "do we auto-add it, and what is about to be grabbed" (scope,
    // constantly changing). Separate tabs because they are separate questions -
    // the backend keeps them apart for the same reason.
    { key: 'sonarr', label: 'Sonarr', path: '/admin/sonarr' },
    // Subtitles is a third question again: not identity, not scope, but what the
    // trailer translation pipeline has actually produced. Its data lives in a
    // different table (SubtitleCache) and is keyed by YouTube video, not series.
    { key: 'subtitles', label: 'Subtitles', path: '/admin/subtitles' },
    // Users asks a fourth question: not identity, scope or production, but
    // *access* - who can sign in, and who can administer.
    { key: 'users', label: 'Users', path: '/admin/users' },
    // Status asks the question none of the others can: are the services this
    // site is built on still answering us? Last, because it is the one tab you
    // open when something is wrong rather than as part of a routine.
    { key: 'status', label: 'Status', path: '/admin/status' },
  ];
</script>

<!-- No own margin: both admin pages lay children out with a flex gap, and
     mb-4 on top of that read as a hole under the tabs. -->
<div role="tablist" class="tabs tabs-bordered">
  {#each TABS as t}
    <button
      role="tab"
      class="tab"
      class:tab-active={current === t.key}
      aria-selected={current === t.key}
      on:click={() => navigate(t.path)}
    >
      {t.label}
    </button>
  {/each}
</div>
