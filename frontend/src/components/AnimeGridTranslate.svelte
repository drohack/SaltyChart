<script lang="ts">
import { options } from '../stores/options';
import DOMPurify from 'dompurify';
// Reactive trigger so title-language changes re-render grid

  export let anime: any[] = [];
  export let hideSequels: boolean = false;
  export let hideInList: boolean = false;
  // Hide adult (18+) content
  export let hideAdult: boolean = false;
  export let inListIds: Set<number> = new Set();
  export let watchedIds: Set<number> = new Set();
  // "Catch up" filter: show only items in otherUserRatedIds that aren't in watchedIds
  export let catchUpMode: boolean = false;
  export let otherUserRatedIds: Set<number> = new Set();
  /** Runs before a card button writes to the list - Home sends its waiting My List save first (`settleListSave`). */
  export let beforeListWrite: () => Promise<void> = async () => {};
  // Toast notification state
  let toastVisible: boolean = false;
  let toastMessage: string = '';

  function showToast(msg: string) {
    toastMessage = msg;
    toastVisible = true;
    setTimeout(() => {
      toastVisible = false;
    }, 2000);
  }

  // ------------------------------------------------------------------
  // Mark-as-watched helper
  // ------------------------------------------------------------------

  async function markAsWatched(show: any) {
    if (!$authToken) {
      showToast('Log in to mark shows');
      return;
    }

    const { season, year } = get(seasonYear);

    try {
      await beforeListWrite();
      const res = await fetch('/api/list/watched', {
        method: 'PATCH',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${$authToken}`
        },
        body: JSON.stringify({ season, year, mediaId: show.id, watched: true })
      });
      if (res.ok) {
        inListIds.add(show.id);
        showToast('Marked as watched');
        dispatch('watched', show.id);
      } else {
        showToast('Failed to mark watched');
      }
    } catch (e) {
      console.error(e);
      showToast('Network error');
    }
  }

  // Add to list as *unwatched* (pre-watch)
  async function addToUnwatched(show: any) {
    if (!$authToken) {
      showToast('Log in to add');
      return;
    }

    if (inListIds.has(show.id)) return;

    const { season, year } = get(seasonYear);

    try {
      await beforeListWrite();
      const res = await fetch('/api/list/watched', {
        method: 'PATCH',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${$authToken}`
        },
        body: JSON.stringify({ season, year, mediaId: show.id, watched: false })
      });
      if (res.ok) {
        inListIds.add(show.id);
        showToast('Added to My List');
        // Home re-reads the list, then opens the show to name if Prompt rename is on.
        dispatch('added', show);
      } else {
        showToast('Failed to add');
      }
    } catch (e) {
      console.error(e);
      showToast('Network error');
    }
  }

  // relation type -> label mapping
  const TAG_LABELS: Record<string, string> = {
    SEQUEL: 'Sequel',
    PREQUEL: 'Prequel',
    SIDE_STORY: 'Side-story',
    SPINOFF: 'Spin-off',
    ADULT: '18+'
  };

  function relationTags(rel: any): string[] {
    if (!rel?.edges) return [];
    const uniq: string[] = [];
    for (const edge of rel.edges) {
      const t = edge?.relationType;
      if (t && TAG_LABELS[t] && !uniq.includes(t)) uniq.push(t);
    }
    return uniq;
  }

  function displayTags(show: any): string[] {
    const tags = relationTags(show.relations);
    if (show.isAdult) tags.push('ADULT');
    return tags;
  }
  // Helper to determine if a show has sequel/prequel relation
  function isSequel(show: any): boolean {
    return relationTags(show.relations).length > 0;
  }

  // Get display title based on user preference
  function getDisplayTitle(show: any): string {
    const lang = $options.titleLanguage;
    if (lang === 'ROMAJI') return show.title.romaji ?? show.title.english ?? show.title.native ?? '';
    if (lang === 'NATIVE') return show.title.native ?? show.title.english ?? show.title.romaji ?? '';
    // default English
    return show.title.english ?? show.title.romaji ?? show.title.native ?? '';
  }

  $: displayedAnime = (() => {
    let arr = anime;
    if (catchUpMode) {
      // Show only items the other user has in their list that I don't have in mine
      return arr.filter((a) => otherUserRatedIds.has(a.id) && !inListIds.has(a.id));
    }
    if (hideAdult) arr = arr.filter((a) => !a.isAdult);
    if (hideSequels) arr = arr.filter((s) => !isSequel(s));
    if (hideInList) arr = arr.filter((a) => !inListIds.has(a.id));
    return arr;
  })();

  import { fade } from 'svelte/transition';
import { dragged } from '../stores/drag';
import { authToken } from '../stores/auth';
import { seasonYear } from '../stores/season';
import { get } from 'svelte/store';
import { createEventDispatcher } from 'svelte';

const dispatch = createEventDispatcher();

  function formatDate(ts: number): string {
    const date = new Date(ts * 1000);
    return date.toLocaleDateString(undefined, {
      month: 'short',
      day: 'numeric'
    });
  }

  const MONTHS = [
    'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
    'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'
  ];

  function formatUnix(ts: number): string {
    return formatDate(ts);
  }

  function formatYMD(d: any): string {
    if (!d || !d.year) return '';
    if (d.day) {
      return `${MONTHS[d.month - 1]} ${d.day}, ${d.year}`;
    }
    if (d.month) {
      return `${MONTHS[d.month - 1]} ${d.year}`;
    }
    return String(d.year);
  }

  function approxMonthYear(d: any, season?: string): string {
    if (d && d.month) return `${MONTHS[d.month - 1]} ${d.year}`;
    if (season && d?.year) return `${capitalize(season.toLowerCase())} ${d.year}`;
    return d?.year ? String(d.year) : '';
  }

  function capitalize(s: string): string {
    return s.charAt(0).toUpperCase() + s.slice(1);
  }

  // Map AniList MediaSource enum -> human readable label
  const SOURCE_LABELS: Record<string, string> = {
    ORIGINAL: 'Original Content',
    MANGA: 'Manga',
    MANHWA: 'Manhwa',
    MANHUA: 'Manhua',
    LIGHT_NOVEL: 'Light Novel',
    VISUAL_NOVEL: 'Visual Novel',
    NOVEL: 'Novel',
    VIDEO_GAME: 'Video Game',
    MULTIMEDIA_PROJECT: 'Multimedia Project',
    DOUJINSHI: 'Doujinshi',
    ANIME: 'Anime',
    BOOK: 'Book',
    OTHER: 'Other'
  };

  function getSourceLabel(src: string | null | undefined): string {
    if (!src) return '';
    if (SOURCE_LABELS[src]) return SOURCE_LABELS[src];
    // Fallback: transform enum-like text to Title Case e.g. "WEB_NOVEL" -> "Web Novel"
    return src
      .split('_')
      .map((w) => w.charAt(0) + w.slice(1).toLowerCase())
      .join(' ');
  }

  // Blur-up cover loading: the tiny `medium` image sits blurred underneath
  // while the full `large` cover fades in once it finishes downloading. The
  // placeholder is then removed outright - leaving hundreds of blurred images
  // live costs a decoded bitmap and a compositing layer each, and merely
  // hiding them leaves invisible covers in the DOM for anything (tests
  // included) that looks for a visible cover image. `error` counts as done
  // too, otherwise a broken cover URL stays at opacity 0 forever, hiding its
  // own alt text.
  function fadeInWhenLoaded(img: HTMLImageElement) {
    const done = () => {
      img.classList.remove('opacity-0');
      img.previousElementSibling?.remove();
    };
    if (img.complete && img.naturalWidth > 0) done();
    else {
      img.addEventListener('load', done, { once: true });
      img.addEventListener('error', done, { once: true });
    }
  }
</script>

<!-- grid of horizontal cards -->
<!-- Responsive grid: 1 column, 2 columns at >=1122px, 3 columns at >=1732px -->
<div class="grid grid-cols-1 2cols:grid-cols-2 3cols:grid-cols-3 gap-6" role="list">
  {#each displayedAnime as show (show.id)}
    {#key show.id}
    <!-- Card -->
    <div
      class="relative flex flex-col bg-base-100 shadow rounded-lg overflow-hidden h-full"
      class:cursor-grab={!inListIds.has(show.id)}
      draggable={!inListIds.has(show.id)}
      role="listitem"
      on:dragstart={(e) => {
        dragged.set(show);
        e.dataTransfer?.setData('text/plain', String(show.id));
      }}
      on:dragend={() => dragged.set(null)}
    >
      {#if !inListIds.has(show.id)}
        <div class="absolute inset-0 bg-accent/10 pointer-events-none"></div>
      {/if}
      <!-- Title row with copy button -->
      <div class="flex items-center justify-between px-3 py-2 border-b border-base-300">
        {#key $options.titleLanguage + '-' + show.id}
          <h3
            class="anime-title m-0 text-xl md:text-xl leading-tight whitespace-normal break-words"
            title={getDisplayTitle(show)}
          >
            {getDisplayTitle(show)}
          </h3>
        {/key}
        <button
          class="btn btn-ghost btn-sm p-1"
          aria-label="Copy title"
          on:click={() => {
            const text = getDisplayTitle(show);
            navigator.clipboard.writeText(text);
            showToast(`${text} copied to clipboard`);
          }}
        >
          <!-- Using Material Design file_copy icon for a familiar Windows feel -->
          <svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5" fill="currentColor" viewBox="0 0 24 24">
            <path d="M16 1H4c-1.1 0-2 .9-2 2v14h2V3h12V1zm3 4H8c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h11c1.1 0 2-.9 2-2V7c0-1.1-.9-2-2-2zm0 16H8V7h11v14z"/>
          </svg>
        </button>
      </div>

      <!-- Row 1: Cover & YouTube thumbnail (equal width/height) -->
      <div class="flex gap-3 px-3 py-1">
        <!-- Cover image (maintains full image, matches height of trailer). It
             opens the show too, so a show with no trailer can still be read,
             named and added from the pop-up - on the name box, the trailer
             waiting (`openname`); the thumbnail is the way in that plays it. -->
        <button
          type="button"
          class="relative shrink-0 w-32 md:w-40 rounded overflow-hidden flex items-stretch cursor-pointer"
          aria-label={`Open ${getDisplayTitle(show)}`}
          data-open-show
          on:click={() => dispatch('openname', show)}
        >
          <img
            src={show.coverImage.medium}
            alt=""
            aria-hidden="true"
            class="absolute inset-0 object-contain w-full h-full blur-sm scale-105"
            loading="lazy"
            decoding="async"
          />
          <img
            src={show.coverImage.large}
            alt={show.title.romaji}
            class="relative object-contain w-full h-full opacity-0 transition-opacity duration-300"
            loading="lazy"
            decoding="async"
            use:fadeInWhenLoaded
          />
        </button>

        <!-- YouTube thumbnail (clickable) -->
        {#if show.trailer?.site === 'youtube'}
          <!-- The accessible name has to name the show. This button's only name
               used to come from the image's `alt`, which was the constant
               "Trailer thumbnail" - so a screen reader announced the same thing
               for every card on the page with no way to tell them apart. `alt`
               being present means no Svelte a11y rule fires, so the clean build
               could not see it. The image is decorative now that the button is
               named, or the show would be announced twice. -->
          <button
            class="relative flex-1 aspect-video rounded overflow-hidden cursor-pointer"
            aria-label={`Play trailer for ${getDisplayTitle(show)}`}
            on:click={() => dispatch('open', show)}
          >
            <img
              src={`https://i.ytimg.com/vi/${show.trailer.id}/hqdefault.jpg`}
              alt=""
              class="absolute inset-0 object-cover w-full h-full"
              loading="lazy" fetchpriority="low"
            />
            <svg
              xmlns="http://www.w3.org/2000/svg"
              viewBox="0 0 24 24"
              class="absolute inset-0 m-auto h-12 w-12 fill-white/90"
              aria-labelledby="play-title"
              role="img"
            >
              <title id="play-title">Play trailer</title>
              <path d="M8 5v14l11-7z" />
            </svg>
          </button>
        {:else}
          <!-- placeholder if no trailer -->
          <div class="flex-1 aspect-video rounded bg-base-200 flex items-center justify-center text-sm text-base-content/60">
            No trailer
          </div>
        {/if}
      </div>

      <!-- Airing information -->
      {#if show.nextAiringEpisode}
        <div class="px-3 py-1 text-sm text-base-content/70 flex justify-between items-center">
          <span>
            Next episode {show.nextAiringEpisode.episode} airs {formatUnix(show.nextAiringEpisode.airingAt)}
          </span>
          {#if getSourceLabel(show.source)}
            <span class="ml-4 whitespace-nowrap">Source: {getSourceLabel(show.source)}</span>
          {/if}
        </div>
      {:else if show.status === 'FINISHED'}
        <div class="px-3 py-1 text-sm text-base-content/70 flex justify-between items-center">
          <span>
            {#if show.episodes}
              {show.episodes} episodes
            {/if}
            aired on {formatYMD(show.endDate) || formatYMD(show.startDate)}
          </span>
          {#if getSourceLabel(show.source)}
            <span class="ml-4 whitespace-nowrap">Source: {getSourceLabel(show.source)}</span>
          {/if}
        </div>
      {:else if show.status === 'NOT_YET_RELEASED'}
        <div class="px-3 py-1 text-sm text-base-content/70 flex justify-between items-center">
          <span>
            {#if show.startDate?.day}
              Airing on {formatYMD(show.startDate)}
            {:else}
              Airing in {approxMonthYear(show.startDate, show.season)}
            {/if}
          </span>
          {#if getSourceLabel(show.source)}
            <span class="ml-4 whitespace-nowrap">Source: {getSourceLabel(show.source)}</span>
          {/if}
        </div>
      {/if}

      <!-- Row 2: Tags (relations, 18+) -->
      {#if displayTags(show).length > 0 || ($authToken && !watchedIds.has(show.id))}
        <div class="px-3 flex flex-wrap gap-2 items-center pb-0">
          {#each displayTags(show) as tag}
            <span class="badge badge-accent text-xs">{TAG_LABELS[tag]}</span>
          {/each}

          {#if $authToken && (!inListIds.has(show.id) || !watchedIds.has(show.id))}
            <div class="ml-auto flex gap-2">
              {#if $authToken && !inListIds.has(show.id)}
                <button
                  class="btn btn-neutral btn-xs shadow"
                  on:click={() => addToUnwatched(show)}
                >
                  watched trailer
                </button>
              {/if}

              {#if $authToken && !watchedIds.has(show.id)}
                <button
                  class="btn btn-neutral btn-xs shadow"
                  on:click={() => markAsWatched(show)}
                >
                  watched 1st ep
                </button>
              {/if}
            </div>
          {/if}
        </div>
      {/if}

      <!-- Row 3: Summary -->
      {#if show.description}
        <div class="px-3 pb-3 text-sm overflow-y-auto max-h-60 flex-1 min-h-0 prose prose-sm dark:prose-invert">
          {@html DOMPurify.sanitize(show.description)}
        </div>
      {/if}
      {#if !show.description}
        <div class="flex-1" />
      {/if}

      <!-- Mark-as-watched button moved to tag row above -->
    </div>
    {/key}
  {/each}
</div>

<!-- Toast notification -->
{#if toastVisible}
  <div
    in:fade={{ duration: 300 }}
    out:fade={{ duration: 300 }}
    class="fixed bottom-4 left-1/2 transform -translate-x-1/2 bg-base-200 text-base-content px-4 py-2 rounded shadow"
  >
    {toastMessage}
  </div>
{/if}
