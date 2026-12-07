<script lang="ts">
  /**
   * One /admin/sonarr row table: the season tables and "Not auto-added" are all
   * this, so they share one `<colgroup>` and one header. Fixed widths
   * (`table-fixed`) are what make separately rendered tables line up when
   * stacked; flow 28 checks every table's cells against its colgroup.
   */
  import { createEventDispatcher } from 'svelte';
  import SonarrEntryRow from './SonarrEntryRow.svelte';
  import type { EntryRow } from '../lib/sonarrReport';

  export let rows: EntryRow[];
  /** Disables the Include buttons while a request is in flight. */
  export let busy = false;

  const dispatch = createEventDispatcher<{ include: EntryRow }>();

  const ENGLISH_TIP =
    'English subtitles or dub on the episodes Sonarr holds - green when every episode has one, red when some or all do not. Blank when Sonarr does not hold the show.';
</script>

<table class="table table-fixed w-full">
  <colgroup>
    <col style="width:3.5rem" /><col /><col style="width:4.5rem" />
    <col style="width:5rem" /><col style="width:9.5rem" />
    <col style="width:3rem" /><col style="width:7rem" /><col style="width:8.5rem" />
    <col style="width:30%" /><col style="width:8.5rem" />
  </colgroup>
  <thead>
    <tr class="opacity-60 text-xs">
      <th></th><th>Title</th><th>TVDB</th><th>Format</th>
      <th>Premieres</th><th class="text-right">Eps</th><th title={ENGLISH_TIP}>English</th><th>Status</th><th>Why</th><th></th>
    </tr>
  </thead>
  <tbody>
    {#each rows as r (r.kind + (r.anilistId ?? r.title))}
      <SonarrEntryRow row={r} {busy} on:include={(e) => dispatch('include', e.detail)} />
    {/each}
  </tbody>
</table>
