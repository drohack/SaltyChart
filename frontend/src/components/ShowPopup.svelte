<script lang="ts">
  // One show, opened from Home (a card, a My List row, the expanded ranking):
  // its trailer, its description and (logged in) the controls to name it and
  // put it in My List. Covers the grid
  // area only - everything left of My List - so the list stays live beside it
  // for placing the show while the trailer plays. Hosted once by Home.
  import { createEventDispatcher, onDestroy } from 'svelte';
  import DOMPurify from 'dompurify';
  import TrailerPlayer from './TrailerPlayer.svelte';
  import { options } from '../stores/options';
  import { userName } from '../stores/auth';
  import { selectedUsers as nicknameSelected } from '../stores/nicknameUsers';
  import { apiJson, QUICK } from '../lib/remote';

  export let show: any = null;
  export let loggedIn = false;
  /** Width in px of My List's column, which the pop-up must leave uncovered. */
  export let rightInset = 0;
  export let prefetchedSubs: Map<string, boolean> = new Map();
  export let prefetchComplete = false;
  export let inList = false;
  export let customName: string | null = null;
  /** 1-based position in My List, or null when the show is not in it. */
  export let rank: number | null = null;
  /** The expanded ranking is open over the pop-up; Escape is that one's. */
  export let covered = false;
  /**
   * Opened any way but the trailer thumbnail: the viewer came to read or name
   * the show, so the trailer waits for a click instead of playing (the owner's
   * call). Home puts the cursor in the name box (`focusNameBox`).
   */
  export let forNaming = false;

  const dispatch = createEventDispatcher();
  let player: TrailerPlayer | null = null;

  /** Pause the trailer; true when it was playing, so only that is resumed. */
  export function pauseTrailer(): boolean {
    return player ? player.pause() : false;
  }

  export function resumeTrailer(): void {
    player?.play();
  }

  function close() {
    dispatch('close');
  }

  function titleIn(s: any, lang: string): string {
    if (lang === 'ROMAJI') return s.title.romaji ?? s.title.english ?? s.title.native ?? '';
    if (lang === 'NATIVE') return s.title.native ?? s.title.english ?? s.title.romaji ?? '';
    return s.title.english ?? s.title.romaji ?? s.title.native ?? '';
  }

  $: title = show ? titleIn(show, $options.titleLanguage) : '';
  // The title in the other spellings, for a show better known by one of them.
  $: altTitles = show
    ? [show.title.english, show.title.romaji].filter((t: string | null) => t && t !== title)
    : [];

  /**
   * Escape closes the pop-up. Bound to the window: a handler on the backdrop
   * would never fire, because nothing ever focuses it.
   */
  function handleWindowKey(e: KeyboardEvent) {
    // In fullscreen, Escape is the browser's own "leave fullscreen" gesture.
    // Closing on it too would take the trailer away when the viewer asked
    // only to come back out of fullscreen.
    if (show && !covered && e.key === 'Escape' && !document.fullscreenElement) close();
  }

  // The grid behind keeps its scroll position: lock the page, not the grid.
  let locked = false;
  $: setLock(!!show);
  function setLock(on: boolean) {
    if (on === locked) return;
    locked = on;
    document.body.style.overflow = on ? 'hidden' : '';
  }
  onDestroy(() => setLock(false));

  $: trailerId = show?.trailer?.site === 'youtube' ? show.trailer.id : null;
  $: poster = show?.coverImage?.extraLarge ?? show?.coverImage?.large ?? null;

  // -- Your name for it ------------------------------------------------
  // Reset only when the show or its saved name changes, so a list reload
  // mid-typing does not wipe what is being typed for a different value.
  let nameValue = '';
  let _nameFor = '';
  $: syncName(show?.id, customName);
  function syncName(id: number | undefined, saved: string | null) {
    const key = `${id}|${saved ?? ''}`;
    if (key === _nameFor) return;
    _nameFor = key;
    nameValue = saved ?? '';
  }

  let nameEl: HTMLInputElement | null = null;
  /**
   * The name box, with its text selected to type over. Called by Home once
   * per way in, never reactively: a list reload must not pull the cursor back
   * after the viewer has moved on.
   */
  export function focusNameBox() {
    nameEl?.focus();
    nameEl?.select();
  }

  function onNameKey(e: KeyboardEvent) {
    if (e.key !== 'Enter') return;
    e.preventDefault();
    if (inList) rename();
    else add();
  }

  function add() {
    dispatch('add');
  }

  /** What is in the name box now. Home saves it with the show however it was added - Add, Enter, or a click on a My List row. */
  export function typedName(): string {
    return nameValue.trim();
  }

  function rename() {
    if (nameValue.trim() === (customName ?? '')) return;
    dispatch('rename', { name: nameValue.trim() });
  }

  // -- Other users' nicknames -------------------------------------------
  // Only the people chosen under "Nicknames from" (Randomize), never yourself,
  // and the section is left out entirely when that leaves nobody - nor is it
  // asked for: the route sits behind the public-list rate limit (publicListLimiter).
  let nicknameList: Array<{ userName: string; nickname: string | null; rank: number | null }> = [];
  $: wantsNicknames = [...$nicknameSelected].some((u) => u !== $userName);
  $: loadNicknames(show?.id, wantsNicknames);
  async function loadNicknames(mediaId: number | undefined, wanted: boolean) {
    nicknameList = [];
    if (!mediaId || !wanted) return;
    try {
      const list = await apiJson<any[]>(`/api/list/nicknames?mediaId=${mediaId}`, {}, {
        timeoutMs: QUICK, label: 'nicknames'
      });
      // Guarded by the id it was asked for: a second show opened before the
      // first answered must not get the first show's nicknames.
      if (show?.id === mediaId) nicknameList = list;
    } catch {
      if (show?.id === mediaId) nicknameList = [];
    }
  }
  $: otherNicknames = nicknameList.filter((n) => $nicknameSelected.has(n.userName) && n.userName !== $userName);
</script>

<svelte:window on:keydown={handleWindowKey} />

{#if show}
  <div
    class="fixed top-0 bottom-0 left-0 z-[60] sm:z-[45] flex items-center justify-center sm:p-4"
    style="right: {rightInset}px;"
    data-show-popup={show.id}
  >
    <!-- svelte-ignore a11y-click-events-have-key-events a11y-no-static-element-interactions
         The dim is a convenience, not the keyboard path: Escape is handled on
         <svelte:window> and there is a labelled close button in the panel. -->
    <!-- The whole page, header included; My List is raised above it (z-50)
         and stays bright as its own box. Dimming only the area left of the
         list would leave a full-height bright column through the header. -->
    <div class="fixed inset-0 bg-black/70" on:click={close}></div>

    <div
      class="popup-panel relative w-full h-full sm:h-auto max-h-full overflow-y-auto bg-base-100 sm:rounded-lg shadow-xl flex flex-col"
      role="dialog"
      aria-label={title}
    >
      <div class="sticky top-0 z-10 bg-base-100 flex items-start gap-2 px-3 py-2 border-b border-base-300">
        <div class="flex-1 min-w-0">
          <h2 class="m-0 text-lg sm:text-xl font-semibold leading-tight break-words" data-popup-title>
            {title}{#if inList && rank != null}<span class="ml-2 opacity-60 tabular-nums">(#{rank})</span>{/if}
          </h2>
          {#if altTitles.length}
            <div class="text-sm opacity-60 leading-snug truncate" title={altTitles.join(' / ')}>{altTitles.join(' / ')}</div>
          {/if}
        </div>
        <!-- A labelled close button: the backdrop is a thin strip on a phone
             and reads as no affordance anywhere. -->
        <button
          class="btn btn-sm btn-circle btn-ghost"
          aria-label="Close trailer"
          on:click={close}
        >&#10005;</button>
      </div>

      <div class="popup-grid p-2 sm:p-3 gap-3">
        <div class="popup-video">
          {#if trailerId}
            {#key trailerId}
              <TrailerPlayer
                bind:this={player}
                videoId={trailerId}
                mediaId={show.id}
                {prefetchedSubs}
                {prefetchComplete}
                autoplay={forNaming ? false : null}
              />
            {/key}
          {:else}
            <div class="relative w-full aspect-video rounded bg-base-200 flex items-center justify-center overflow-hidden" data-no-trailer>
              <img src={show.coverImage?.large} alt="" class="h-full object-contain opacity-60" />
              <span class="absolute bottom-3 left-1/2 -translate-x-1/2 badge badge-neutral">No trailer yet</span>
            </div>
          {/if}
        </div>

        <div class="popup-side">
          <div class="popup-side-scroll text-sm">
            <!-- Recognising the show is the poster's job; with no trailer the
                 video box already shows it, so it is not shown twice. -->
            {#if trailerId && poster}
              <img src={poster} alt="" class="popup-poster rounded" data-popup-poster />
            {/if}
            <div class="popup-side-text" data-popup-side-text>
            {#if otherNicknames.length}
              <div class="popup-nicks">
              <h3 class="font-semibold mb-1 mt-0 text-sm">Other users' nicknames</h3>
              <ul class="flex flex-col gap-1 mb-3" data-popup-nicknames>
                {#each otherNicknames as n}
                  <li class="rounded bg-base-200 px-2 py-1" data-nickname-row={n.userName}>
                    <div class="flex items-baseline justify-between gap-2">
                      <span class="font-medium truncate">{n.userName}</span>
                      {#if n.rank != null}<span class="text-xs opacity-60 shrink-0">#{n.rank}</span>{/if}
                    </div>
                    {#if n.nickname}<div class="break-words leading-snug">{n.nickname}</div>{/if}
                  </li>
                {/each}
              </ul>
              </div>
            {/if}
            {#if show.description}
              <!-- Large type: the page is often cast to a TV and read from the
                   sofa. Plain text sizes: there is no typography plugin, so
                   `prose` classes would size nothing. -->
              <div class="text-base leading-relaxed break-words" data-popup-description>
                {@html DOMPurify.sanitize(show.description)}
              </div>
            {:else}
              <p class="italic opacity-60 m-0 text-base">No description yet.</p>
            {/if}
            </div>
          </div>
        </div>
      </div>

      {#if loggedIn}
        <div class="popup-foot flex flex-wrap items-center gap-2 px-3 pb-3" data-popup-foot>
          <label for="popup-name" class="text-sm font-medium whitespace-nowrap">Your name for it</label>
          <input
            id="popup-name"
            class="input input-bordered input-sm flex-1 min-w-[10rem]"
            placeholder={title}
            bind:value={nameValue}
            bind:this={nameEl}
            on:keydown={onNameKey}
            on:input={() => { if (inList) rename(); }}
            data-popup-name
          />
          {#if inList}
            <button
              class="btn btn-error btn-outline btn-sm"
              on:click={() => dispatch('remove')}
              data-popup-remove
            >Remove from My List</button>
            <span
              class="min-w-[7.5rem] h-8 px-3 rounded-btn border-2 border-primary text-primary font-semibold flex items-center justify-center text-sm"
              data-ranked-label
            >Placed #<span class="inline-block min-w-[2ch] text-left tabular-nums">{rank ?? '?'}</span></span>
          {:else}
            <button class="btn btn-primary btn-sm min-w-[7.5rem]" on:click={add} data-popup-add>Add to My List</button>
          {/if}
        </div>
      {/if}
    </div>
  </div>
{/if}

<style>
  /* Video and description side by side once the panel is wide enough for
     both; below that they stack, the description under the video. A size
     container on the panel, not a media query: the panel's width is the
     window less My List, which no breakpoint knows. Side by side starts at
     56rem: at 46rem a 1024x768 window left the trailer 372px wide beside a
     description column, where stacked it gets the panel's whole width. */
  .popup-panel { container-type: inline-size; }
  .popup-grid { display: grid; grid-template-columns: minmax(0, 1fr); }
  .popup-video { min-width: 0; }
  /* Never taller than the window allows: stacked, the title row, the
     description strip and the foot stay on screen with the video between
     them. The floor keeps a short, wide window (a phone on its side) from
     shrinking the trailer to nothing; that one scrolls instead. */
  .popup-video :global(.sc-player) {
    width: min(100%, max(18rem, calc((100vh - 21rem) * 16 / 9)));
    margin-inline: auto;
  }
  /* Stacked: a strip under the video, the poster at its left and the text
     scrolling beside it. */
  .popup-side-scroll { display: flex; gap: 0.75rem; max-height: 8rem; }
  .popup-poster { flex: none; height: 8rem; width: auto; object-fit: contain; }
  .popup-side-text { flex: 1; min-width: 0; overflow-y: auto; }
  /* A phone: a full-screen sheet (the classes above) that scrolls as one,
     stacked video -> name and Add -> description -> nicknames, so Add is
     reachable without scrolling past the description. `display: contents`
     lets the foot, which is outside the grid, sit between its children. */
  @media (max-width: 639.98px) {
    .popup-grid { display: contents; }
    .popup-video { order: 1; padding: 0.5rem 0.5rem 0.75rem; }
    .popup-video :global(.sc-player) { width: 100%; }
    .popup-foot { order: 2; }
    .popup-side { order: 3; padding: 0 0.75rem 0.75rem; }
    .popup-side-scroll { max-height: none; align-items: flex-start; }
    .popup-poster { height: 9rem; }
    .popup-side-text { overflow: visible; display: flex; flex-direction: column; }
    .popup-nicks { order: 2; margin-top: 0.75rem; }
  }
  @container (min-width: 56rem) {
    /* The trailer gets most of the width: the description column is a
       quarter of the panel, never under 14rem. */
    .popup-grid { grid-template-columns: minmax(0, 1fr) minmax(14rem, 25%); }
    .popup-video :global(.sc-player) { width: min(100%, calc((100vh - 11rem) * 16 / 9)); }
    /* The column is as tall as the video, absolutely placed so a long
       description cannot stretch the row: the poster takes the top third
       (the owner's call), and the text under it scrolls on its own. */
    .popup-side { position: relative; min-height: 0; }
    .popup-side-scroll { position: absolute; inset: 0; max-height: none; flex-direction: column; }
    .popup-poster { height: 33%; width: 100%; }
  }
</style>
