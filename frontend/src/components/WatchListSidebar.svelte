<script lang="ts">
  import { options } from '../stores/options';
  export let list: any[] = [];
  // Season & year of the current list (e.g. "SPRING", 2025)
  export let season: string;
  export let year: number;
  // Current user's display name (nullable when not logged in)
  export let user: string | null = null;
import { dragged } from '../stores/drag';
import { authToken } from '../stores/auth';
// Reactive trigger for title-language changes
/**
 * Get display title based on user's language preference and custom labels.
 */
function getItemTitle(item: any): string {
  const custom = customNames[item.id];
  if (custom) return custom;
  const lang = $options.titleLanguage;
  if (lang === 'ROMAJI') return item.title?.romaji || item.title?.english || item.title?.native || '';
  if (lang === 'NATIVE') return item.title?.native || item.title?.english || item.title?.romaji || '';
  return item.title?.english || item.title?.romaji || item.title?.native || '';
}

import { createEventDispatcher } from 'svelte';
import { beforeUpdate, afterUpdate, tick } from 'svelte';
import { insertAt, moveIndex, nudgeTarget } from '../lib/rankPlacement';

// ---------------------------------------------------------------------------
// Mobile-friendly behaviour
// ---------------------------------------------------------------------------
// `collapsed` indicates whether the sidebar is currently hidden (slid outside
// of the viewport).  We expose a local toggle button on small screens to let
// the user minimise / restore the list so the Anime grid becomes visible on a
// phone.
//
// Below the `sm` breakpoint this <aside> is `w-full`, so an open sidebar covers
// the entire viewport and the grid is unreachable. It used to default to `false`
// unconditionally, which meant every fresh page load on a phone landed on a
// full-screen list - and because the flag was component-local, dismissing it
// only lasted until the next reload. Home owns it now (`bind:collapsed`) and
// persists the choice per user; the default here matches the breakpoint the
// component's own classes key off.
export let collapsed = typeof window !== 'undefined' && window.innerWidth < 640;

// Home's show pop-up covers everything left of this column, so it needs the
// column's width - and while it (or the expanded ranking) is open the list is
// raised above the dim, or the rows would sit under it and placing a show
// would mean closing it.
export let width = 0;
export let raised = false;
/** The show in Home's pop-up (null when closed), and the one being placed. */
export let openShow: any = null;
export let placingId: number | null = null;
$: openId = openShow?.id ?? null;
// With the pop-up's show not in the list yet, a click on a row adds it there.
$: clickToAdd = openShow != null && !list.some((i) => i.id === openShow.id);

// Both toggles announce the new state as well as setting it. Home needs to know
// this was a *user choice* rather than the width default, and it must not try to
// infer that by diffing `collapsed` across a reactive pass - it did, and the
// inference was wrong whenever a stored value disagreed with the default (see
// the `sidebarChoiceMade` comment in Home.svelte).
/** On a phone, opened over the show pop-up by its Add - above the sheet, and its hide tab goes back to the show. */
export let overShow = false;

function hideSidebar() {
  // Opened over the show by Add, not by the viewer: closing it is not a choice
  // about My List, so Home puts it back as it was instead of saving anything.
  if (overShow) {
    dispatch('closedrawer');
    return;
  }
  collapsed = true;
  dispatch('collapse', true);
}

function showSidebar() {
  collapsed = false;
  dispatch('collapse', false);
}

$: collapsedClass = collapsed ? 'translate-x-full sm:translate-x-0' : '';
  const dispatch = createEventDispatcher();

  /* --------------------------------------------------------------
   * Share-as-image helper
   * ------------------------------------------------------------*/
  let sidebarEl: HTMLElement; // reference to <aside>

  async function shareMyList() {
    if (!sidebarEl) return;

    /* ----------------------------------------------------------
     * Clone sidebar so we never mutate the live layout
     * --------------------------------------------------------*/
    const workEl = sidebarEl.cloneNode(true) as HTMLElement;

    /* Wrap clone in a container so we can easily measure exact width/height
       without interference from Tailwind fixed/top/bottom utilities that
       exist on the real sidebar. */
    const wrapper = document.createElement('div');
    wrapper.style.position = 'absolute';
    wrapper.style.top = '0';
    wrapper.style.left = '-10000px';
    wrapper.style.overflow = 'hidden';
    wrapper.style.margin = '0';

    // Clean positioning utilities from the clone to prevent full-viewport
    // height.
    workEl.classList.forEach((cls) => {
      if (/^top-/.test(cls) || /^bottom-/.test(cls) || cls === 'h-full' || cls.includes('inset')) {
        workEl.classList.remove(cls);
      }
    });

    workEl.style.top = 'auto';
    workEl.style.bottom = 'auto';
    workEl.style.position = 'static';

    wrapper.appendChild(workEl);
    document.body.appendChild(wrapper);

    // Target the <ul> inside the clone for sizing tweaks
    const ul = workEl.querySelector('ul');
    if (!ul) {
      workEl.remove();
      return;
    }

    // Expand to show full list with no scrollbars & keep titles on one line
    // Remove Tailwind scroll-related classes from the clone to avoid embedded
    // scrollbars in the captured image.
    ul.classList.forEach((cls) => {
      if (/max-h|overflow-y-auto/.test(cls)) ul.classList.remove(cls);
    });

    ul.style.maxHeight = 'none';
    ul.style.height = 'auto';
    // The edge-to-edge margin is for the live list's scrollbar.
    ul.style.marginRight = '0';
    ul.style.paddingRight = '0';
    ul.style.overflowY = 'visible';
    ul.style.overflowX = 'visible';
    ul.style.whiteSpace = 'nowrap';
    ul.style.width = 'max-content';

    workEl.style.width = 'max-content';

    // Ensure the heading isn’t clipped vertically in the capture.
    const heading = workEl.querySelector('h3') as HTMLElement | null;
    if (heading) {
      heading.style.lineHeight = '1.45';
      heading.style.paddingBottom = '8px';
    }
    workEl.style.padding = '0';

    // Wait for layout pass so we can compute correct widths and avoid title
    // wrapping.
    await tick();

    // Let the entire sidebar dictate width (includes heading + padding) then
    // add a tiny buffer so longest text never clips.
    const targetWidth = workEl.scrollWidth + 8;
    workEl.style.width = `${targetWidth}px`;
    // Allow full-content width by removing class-based min/max constraints
    workEl.style.minWidth = '0';
    workEl.style.maxWidth = 'none';

    // (No changes to original sidebar now that we use a clone)

    // Hide the share button itself so it doesn't appear in the capture
    const shareBtn = workEl.querySelector('[data-share-btn]') as HTMLElement | null;
    const btnDisplay = shareBtn?.style.display ?? '';
    if (shareBtn) shareBtn.style.display = 'none';

    // The pop-up's placing aids are for the screen, not the picture.
    workEl.querySelectorAll('[data-share-hide]').forEach((el) => el.remove());
    workEl.querySelectorAll('[data-open], [data-placing]').forEach((el) => {
      el.classList.remove('ring-2', 'ring-inset', 'ring-primary', 'bg-primary/20');
      el.classList.add('bg-base-100');
    });

    // Eliminate possible scrollbars inside the list.
    ul.style.overflowY = 'visible';
    ul.style.overflowX = 'visible';
    ul.style.maxHeight = 'none';
    ul.style.height = 'auto';

    // Re-compute height now that width is fixed.
    workEl.style.height = `${workEl.scrollHeight}px`;

    // Declared before the try so the finally block can always restore/clean up
    // even if an early await (e.g. the dynamic import) throws - otherwise the
    // finally itself throws a ReferenceError and leaks the off-screen clone.
    let posters: HTMLImageElement[] = [];
    let posterDisplay: string[] = [];
    let borderFix: HTMLStyleElement | null = null;
    let items: HTMLLIElement[] = [];
    let itemBorders: string[] = [];

    try {
      // Lazy-load dom-to-image-more only when the user clicks Share so it
      // doesn't bloat the initial bundle. Bundled locally (previously CDN).
      const domToImageMod = await import('dom-to-image-more');
      // The library exports its API both as default and as named exports. We
      // normalise so `toJpeg` is always available regardless of the bundle
      // format.
      const toJpeg = (domToImageMod.toJpeg ?? domToImageMod.default?.toJpeg) as (
        node: HTMLElement,
        opts: any
      ) => Promise<string>;
      // Ensure we capture from the very top so the heading is fully visible.
      workEl.scrollTop = 0;

      // Determine background colour to use for the capture (fallback to first
      // list item’s background if the sidebar is transparent).
      const firstItem = workEl.querySelector('li');
      const bgOverride = firstItem
        ? getComputedStyle(firstItem).backgroundColor || '#ffffff'
        : '#ffffff';

      // Measure wrapper to include any box-shadow/padding adjustments
      await tick();
      let { width: captureWidth, height: captureHeight } = wrapper.getBoundingClientRect();

      // Add 2-px safety buffer so nothing is clipped on the right.
      captureWidth += 2;
      wrapper.style.width = `${captureWidth}px`;
      wrapper.style.height = `${captureHeight}px`;

      // heading line-height already adjusted earlier on clone; do not touch
      // original sidebar.

      // Temporarily hide poster <img> elements to avoid CORS-tainted canvas
      // (remote images cause the captured canvas to be cleared, resulting in
      // a blank white output). They are restored in the finally block.
      posters = Array.from(workEl.querySelectorAll('img'));
      posterDisplay = posters.map((p) => p.style.display);
      posters.forEach((p) => (p.style.display = 'none'));

      // Add a temporary style element that forces all borders transparent so
      // dom-to-image doesn’t fall back to white when CSS variables are lost.
      borderFix = document.createElement('style');
      borderFix.textContent = '*{border-color:transparent !important;}';
      workEl.prepend(borderFix);

      // Remove list-item borders-they render as white lines in the exported
      // image because CSS variables aren’t resolved in the cloned DOM.
      items = Array.from(workEl.querySelectorAll('li'));
      itemBorders = items.map((it) => it.style.border);
      items.forEach((it) => (it.style.border = 'none'));

      const dataUrl = await toJpeg(wrapper, {
        bgcolor: bgOverride,
        quality: 0.95,
        cacheBust: true,
        pixelRatio: 2,
        width: captureWidth,
        height: captureHeight
      });

      const w = window.open();
      if (w) {
        // Write a complete HTML document so the browser renders the image
        // immediately instead of keeping a blank about:blank page.
        w.document.open();
        w.document.write(`<!DOCTYPE html><html><head><meta charset=\"utf-8\" /><title>My Anime List</title><style>html,body{margin:0;padding:0;display:flex;justify-content:center;align-items:center;height:100vh;background:#fff} img{max-width:100vw;max-height:100vh;width:auto;height:auto}</style></head><body><img src=\"${dataUrl}\" alt=\"My List\" /></body></html>`);
        w.document.close();
      }
    } catch (e) {
      console.error('Failed to export list', e);
    } finally {
      posters.forEach((p, idx) => (p.style.display = posterDisplay[idx]));
      borderFix?.remove();
      // restore list-item borders in clone (redundant but safe)
      items.forEach((it, idx) => (it.style.border = itemBorders[idx]));
      wrapper.remove();
    }
  }

  /* --------------------------------------------------------------
   * List manipulation helpers
   * ------------------------------------------------------------*/
  /** One update for the add and its name, so Home saves them together. */
  function addItemAt(item: any, index: number, name = '') {
    if (list.some((i) => i.id === item.id)) return;
    list = insertAt(list, { ...item, watchedAt: null }, index);
    if (name) customNames = { ...customNames, [item.id]: name };
    emitUpdate();
  }

  /** A card dropped in from the grid. Home decides whether to open it to name (Prompt rename). */
  function dropFromGrid(index: number) {
    addItemAt($dragged, index);
    dispatch('added', $dragged);
  }

  function move(from: number, to: number) {
    const updated = moveIndex(list, from, to);
    if (!updated) return;
    list = updated;
    emitUpdate();
  }

  // Index of item being dragged from inside the list (-1 when dragging from grid)
  let dragIdx: number = -1;

  // Placeholder index where the drop would occur (0..list.length). -1 = none
  let placeholder: number = -1;

  // Custom labels keyed by mediaId
  let customNames: Record<number, string> = {};

  /** Renaming a show is Home's pop-up, opened on its name box (`name`). */
  function nameRow(item: any) {
    if (pendingPick) {
      clearTimeout(pendingPick);
      pendingPick = null;
    }
    dispatch('name', item);
  }

  function emitUpdate() {
    dispatch(
      'update',
      list.map((a) => ({ mediaId: a.id, customName: customNames[a.id] ?? null, watchedAt: a.watchedAt ?? null }))
    );
  }

  /** Home's pop-up puts its show in: at an index or either end, with the name typed for it. */
  export function addShow(item: any, index: number | 'TOP' | 'BOTTOM', name = '') {
    addItemAt(item, index === 'TOP' ? 0 : index === 'BOTTOM' ? list.length : index, name);
  }

  /** Set (or, given only spaces, clear) a show's name in the list. */
  export function setName(id: number, name: string) {
    const trimmed = name.trim();
    if (trimmed) customNames[id] = trimmed;
    else delete customNames[id];
    customNames = customNames;
    emitUpdate();
  }

  // -- Placing the pop-up's show ----------------------------------------
  // The same aids as Randomize's Watched rail: arrows, a click on the show it
  // beats, "put it last". An arrow press moves the row out from under the
  // mouse, so the next click of a repeated press would land on whichever show
  // slid into its place - clicks on other rows are ignored for a moment after
  // one, and the list is scrolled by the distance the row moved.
  let anchorTop: number | null = null;
  let lastNudgeAt = 0;
  const NUDGE_GUARD_MS = 500;

  /** The click target under the last row: "add it last" or "put it last". */
  $: showLast = clickToAdd || (placingId != null && list.some((it) => it.id === placingId));

  export function nudge(d: number) {
    const i = list.findIndex((it) => it.id === placingId);
    if (i === -1) return;
    lastNudgeAt = Date.now();
    const to = nudgeTarget(i, d, list.length);
    if (to == null) return;
    anchorTop = (listEl?.querySelector('[data-placing]') as HTMLElement | null)?.getBoundingClientRect().top ?? null;
    move(i, to);
  }

  function placeLast() {
    if (clickToAdd) {
      if (Date.now() - lastNudgeAt < NUDGE_GUARD_MS) return;
      lastNudgeAt = Date.now();
      dispatch('addat', list.length);
      return;
    }
    const i = list.findIndex((it) => it.id === placingId);
    if (i === -1 || i === list.length - 1) return;
    if (Date.now() - lastNudgeAt < NUDGE_GUARD_MS) return;
    lastNudgeAt = Date.now();
    move(i, list.length);
  }

  // A row click places the open show; a double-click on a row opens that row's
  // show instead. Its first click arrives first, so a pick waits out the
  // double-click time and a double-click cancels it - otherwise a double-click
  // would move the placed show and then open the other one.
  const DOUBLE_CLICK_MS = 300;
  let pendingPick: ReturnType<typeof setTimeout> | null = null;

  function onRowClick(e: MouseEvent, item: any) {
    if (e.detail > 1) return; // the second click of a double-click
    if (!clickToAdd && (placingId == null || item.id === placingId)) return;
    if (pendingPick) clearTimeout(pendingPick);
    pendingPick = setTimeout(() => {
      pendingPick = null;
      const i = list.findIndex((it) => it.id === item.id);
      if (i !== -1) pickRow(item, i);
    }, DOUBLE_CLICK_MS);
  }

  function pickRow(item: any, i: number) {
    if (Date.now() - lastNudgeAt < NUDGE_GUARD_MS) return; // a repeated press, not a pick
    if (clickToAdd) {
      lastNudgeAt = Date.now();
      dispatch('addat', i);
      return;
    }
    if (placingId == null || item.id === placingId) return;
    const from = list.findIndex((it) => it.id === placingId);
    if (from === -1) return;
    lastNudgeAt = Date.now(); // a double-click is one pick, not two
    move(from, i);
  }

  // Keep the open row in view when it opens and when the arrows or a click
  // move it - never during a drag, which has its own edge auto-scroll. The
  // scroll restore runs first, in this same callback: as a separate,
  // later-registered afterUpdate it would undo every scroll made here.
  let lastShownKey = '';
  afterUpdate(() => {
    if (listEl) listEl.scrollTop = _savedScroll;
    const idx = openId == null ? -1 : list.findIndex((it) => it.id === openId);
    const key = `${openId}:${idx}`;
    if (key === lastShownKey) return;
    lastShownKey = key;
    if (!listEl || idx === -1 || dragIdx !== -1) { anchorTop = null; return; }
    const el = listEl.querySelector('[data-open]') as HTMLElement | null;
    if (!el) return;
    // An arrow press keeps the row where it was on screen (under the mouse)...
    if (anchorTop != null) {
      listEl.scrollTop += el.getBoundingClientRect().top - anchorTop;
      anchorTop = null;
    }
    // ...unless that is out of view, as after the list was scrolled away.
    const r = el.getBoundingClientRect(), L = listEl.getBoundingClientRect();
    if (r.top < L.top + 8 || r.bottom > L.bottom - 8) listEl.scrollTop += r.top - L.top - L.height / 2;
  });

  /** Take a show off the list (Remove from My List, in Home's pop-up). */
  export function removeShow(id: number) {
    if (!list.some((it) => it.id === id)) return;
    list = list.filter((it) => it.id !== id);
    emitUpdate();
  }

  // Take names from the list Home passes in. Only a new `list` may run this:
  // an inline `$:` block would also re-run when a name is cleared, and copy
  // the old name straight back from the not-yet-updated list.
  function seedNames(items: any[]) {
    for (const it of items) {
      if (it.customName && !customNames[it.id]) customNames[it.id] = it.customName;
    }
    customNames = customNames;
  }
  $: seedNames(list);

  function overListItem(target: EventTarget): boolean {
    return (target as HTMLElement).closest('li') !== null;
  }

  /**
   * Determine placeholder index (before/after current list item) based on
   * cursor position.
   */
  function calcPlaceholder(target: EventTarget, y: number, idx: number): number {
    const rect = (target as HTMLElement).getBoundingClientRect();
    const before = y < rect.top + rect.height / 2;
    return before ? idx : idx + 1;
  }

  // Reference to the <ul> list for more precise placeholder calculation
  let listEl: HTMLUListElement;

  /* --------------------------------------------------------------
   * Auto-scroll when dragging near top/bottom & wheel scroll helper
   * ------------------------------------------------------------*/
  const EDGE_PX = 40; // distance from edge to start auto scroll
  const SCROLL_SPEED = 12; // px per tick
  let scrollTimer: any = null;

  function startAutoScroll(dir: number) {
    if (dir === 0) {
      stopAutoScroll();
      return;
    }
    if (scrollTimer) return; // already running
    scrollTimer = setInterval(() => {
      listEl?.scrollBy({ top: dir * SCROLL_SPEED, behavior: 'auto' });
    }, 20);
  }

  function stopAutoScroll() {
    if (scrollTimer) {
      clearInterval(scrollTimer);
      scrollTimer = null;
    }
  }

  // Generic scroll preservation across any reactive update; restored at the
  // top of the keep-in-view afterUpdate above.
  let _savedScroll = 0;
  beforeUpdate(() => {
    if (listEl) _savedScroll = listEl.scrollTop;
  });


</script>

<style>
  /* allow long single-word titles to wrap when needed */
  .force-wrap {
    overflow-wrap: anywhere;
  }
</style>

<!-- From sm up the list starts where the header ends (68px, the same at
     every width measured from 640 to 2560), level with the season row. -->
<aside
  bind:this={sidebarEl}
  bind:clientWidth={width}
  class="fixed {overShow ? 'z-[65]' : raised ? 'z-50' : 'z-40'} \
    right-0 \
    top-0 sm:top-[4.25rem] \
    bottom-0 \
    bg-base-200 p-3 rounded sm:rounded shadow-lg overflow-visible flex flex-col \
    w-full sm:w-[calc(12.5vw-1rem)] max-w-none sm:max-w-[24rem] \
    min-w-0 sm:min-w-[14.5rem] 2cols:sm:min-w-[17.5rem] \
    pl-4 sm:pl-0 \
    transition-transform duration-300 transform {collapsedClass}"
  on:dragover={(e) => {
    e.preventDefault();

    // Auto-scroll when near edges while dragging
    if (listEl) {
      const rect = listEl.getBoundingClientRect();
      const y = e.clientY;
      let dir = 0;
      if (y < rect.top + EDGE_PX) dir = -1;
      else if (y > rect.bottom - EDGE_PX) dir = 1;
      startAutoScroll(dir);
    }

    // When dragging over empty space in the sidebar we keep the current
    // placeholder unless the cursor is below the last list item - in that
    // case we show it at the very end. This prevents flickering caused by
    // rapidly alternating events on the gaps created by `space-y-*`.
    if (!overListItem(e.target)) {
      if (listEl) {
        const ulRect = listEl.getBoundingClientRect();
        if (e.clientY > ulRect.bottom) {
          placeholder = list.length; // after last item
        }
      }
    }
  }}
  on:dragleave={(e) => {
    if (e.currentTarget === e.target) {
      placeholder = -1; // left sidebar
      stopAutoScroll();
    }
  }}
  on:drop={(e) => {
    e.preventDefault();
    const fromGrid = dragIdx === -1; // true when dragging in from AnimeGrid

    if (fromGrid && $dragged) {
      dropFromGrid(placeholder === -1 ? list.length : placeholder);
    } else if (!fromGrid && placeholder !== -1) {
      move(dragIdx, placeholder);
    }

    // Reset state
    dragIdx = -1;
    placeholder = -1;

    stopAutoScroll();
  }}
>
  <!-- Slide/hide handle shown on mobile. Appears as a small tab anchored to the
       left edge of the sidebar; z-10 because rows are positioned while a show
       is being placed, and would otherwise cover it. -->
  <button
    class="sm:hidden absolute z-10 left-0 top-1/2 -translate-y-1/2 bg-base-200 rounded-l px-3 py-6 shadow flex items-center justify-center min-w-[44px]"
    title="Hide My List"
    on:click={hideSidebar}
    aria-label="Hide My List"
  >
    <svg xmlns="http://www.w3.org/2000/svg" class="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
      <path stroke-linecap="round" stroke-linejoin="round" d="M9 5l7 7-7 7" />
    </svg>
  </button>
  <!-- sm:pl-1.5: the aside has no left padding from sm up, so the title met
       its edge once the pop-up raises the list as a box of its own. -->
  <div class="mb-2 sm:pl-1.5">
  <div class="flex items-start gap-2">
    <h3 class="flex-1 min-w-0 text-lg font-bold leading-tight truncate">
      {season} {year} - {user ?? 'Guest'}
    </h3>

    <!-- Share button -->
    <button
      class="btn btn-xs btn-ghost" title="Share list as image" on:click={shareMyList} data-share-btn
    >
      <!-- Material Design share icon, matching main grid copy icon style -->
      <svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5" fill="currentColor" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M18 16.08c-.76 0-1.44.3-1.96.77L8.91 12.7c.05-.23.09-.46.09-.7s-.03-.47-.09-.7l7.02-4.11c.54.5 1.25.81 2.04.81 1.66 0 3-1.34 3-3s-1.34-3-3-3-3 1.34-3 3c0 .24.04.47.09.7l-7.02 4.11c-.54-.5-1.25-.81-2.04-.81-1.66 0-3 1.34-3 3s1.34 3 3 3c.79 0 1.5-.31 2.04-.81l7.12 4.17c-.05.21-.08.43-.08.65 0 1.72 1.39 3.11 3.11 3.11 1.72 0 3.11-1.39 3.11-3.11s-1.39-3.11-3.11-3.11z"/>
      </svg>
    </button>

    <span
      class="tooltip tooltip-left text-left whitespace-pre-line relative z-45"
      data-tip={`Drag series here from the main grid\nDouble-click an item in My List to change its title`}
      data-list-help
    >
      <svg xmlns="http://www.w3.org/2000/svg" class="h-4 w-4 opacity-60 cursor-help" fill="currentColor"
        viewBox="0 0 24 24" aria-hidden="true">
        <path fill="none" d="M0 0h24v24H0z"/>
        <path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 18c-4.41 0-8-3.59-8-8s3.59-8 8-8 8 3.59 8 8-3.59 8-8 8z"/>
        <path d="M11 16h2v-2h-2v2zm0-4h2V7h-2v5z"/>
      </svg>
    </span>
  </div>
  <!-- Full width, so Expand ranking lines up with the list's right edge
       rather than stopping short of the share and help icons. The same
       button as Randomize's Watched rail, so the two big views feel like
       one feature; PC only, the big view needs the room left of the list. -->
  <div class="flex items-center justify-between gap-2">
    <!-- nowrap: the share image copies this box's measured width and draws the
         text a little wider, which wrapped "My List" over the first show. -->
    <span class="text-sm opacity-70 whitespace-nowrap" data-list-label>My List</span>
    {#if $authToken}
      <button type="button" class="hidden lg:inline-flex btn btn-xs btn-outline normal-case shrink-0"
        data-list-expand data-share-hide disabled={!list.length}
        on:click={() => dispatch('expand')}>Expand ranking</button>
    {/if}
  </div>
  </div>

  {#if placingId != null && list.some((it) => it.id === placingId)}
    <p class="text-xs mb-2 sm:pl-1.5 text-base-content/70" data-share-hide data-placing-hint>Click the show it beats, or use the arrows.</p>
  {:else if clickToAdd && list.length}
    <p class="text-xs mb-2 sm:pl-1.5 text-base-content/70" data-share-hide data-click-to-add-hint>Click a show to add this one above it.</p>
  {/if}

  {#if list.length === 0}
    <div class="text-sm text-base-content/60">Drag series here</div>
  {:else}
    <!-- -mr-3 pr-3: the list reaches the box's right edge, so its scrollbar
         sits against the page's instead of 12px short of it; the rows keep
         their width. -->
    <ul class="space-y-2 overflow-y-auto max-h-[calc(100vh-10rem)] pt-2 {showLast ? 'pb-0' : 'pb-8'} -mr-3 pr-3" bind:this={listEl}>
      {#each list as item, i (item.id)}
        <!-- Placeholder before item -->
        {#if placeholder === i}
          <li class="h-3 bg-primary/40 rounded transition-all"></li>
        {/if}

        <!-- svelte-ignore a11y-click-events-have-key-events a11y-no-noninteractive-element-interactions
             A row click only places the pop-up's show; the keyboard path is
             the arrow keys (Home) and the row's own title button. -->
        <li
          data-list-row={item.id}
          data-open={item.id === openId ? '' : undefined}
          data-placing={item.id === placingId ? '' : undefined}
          class={
            `p-2 rounded text-sm shadow flex items-center gap-2 ` +
            (item.id === placingId ? 'ring-2 ring-inset ring-primary bg-primary/20 ' : '') +
            (item.id !== placingId && (clickToAdd || placingId != null)
              ? "cursor-pointer relative before:content-[''] before:absolute before:inset-x-1 before:-top-[6px] before:h-1 before:rounded-full before:bg-primary before:opacity-0 hover:before:opacity-100 "
              : 'cursor-grab ') +
            (item.id === placingId
              ? ''
              : customNames[item.id]
                ? 'bg-secondary/10 hover:bg-secondary/20 '
                : 'bg-base-100 ') +
            (dragIdx === i && placeholder !== -1 ? 'invisible' : '')
          }
          on:click={(e) => onRowClick(e, item)}
          draggable="true"
          on:dragstart={() => (dragIdx = i)}
          on:dragend={() => {
            dragIdx = -1;
            placeholder = -1;
            stopAutoScroll();
          }}
          on:dragover={(e) => {
            e.preventDefault();
            placeholder = calcPlaceholder(e.currentTarget, e.clientY, i);

            // auto scroll when hovering list item near edges
            if (listEl) {
              const rect = listEl.getBoundingClientRect();
              const y = e.clientY;
              let dir = 0;
              if (y < rect.top + EDGE_PX) dir = -1;
              else if (y > rect.bottom - EDGE_PX) dir = 1;
              startAutoScroll(dir);
            }
          }}
          on:drop={(e) => {
            e.preventDefault();

            const fromGrid = dragIdx === -1;
            if (fromGrid && $dragged) {
              dropFromGrid(placeholder === -1 ? list.length : placeholder);
            } else if (!fromGrid && placeholder !== -1) {
              move(dragIdx, placeholder);
            }

            dragIdx = -1;
            placeholder = -1;
          }}>
          <!-- Material ‘grip-vertical’ icon (six dots) to match Copy/Settings icons -->
          <svg
            xmlns="http://www.w3.org/2000/svg"
            viewBox="0 0 24 24"
            fill="currentColor"
            class="w-5 h-5 opacity-60 shrink-0"
            aria-labelledby="drag-title-{item.id}"
            role="img"
          >
            <title id="drag-title-{item.id}">Drag handle</title>
            <path d="M10 4a2 2 0 11-4 0 2 2 0 014 0zm0 8a2 2 0 11-4 0 2 2 0 014 0zm-2 8a2 2 0 100-4 2 2 0 000 4zm8-16a2 2 0 114 0 2 2 0 01-4 0zm0 8a2 2 0 114 0 2 2 0 01-4 0zm2 8a2 2 0 100-4 2 2 0 000 4z" />
          </svg>

          {#key $options.titleLanguage + '-' + item.id}
          <button
            type="button"
            class="flex-1 whitespace-normal break-words force-wrap text-left bg-transparent p-0 border-none focus:outline-none"
            title={getItemTitle(item)}
            data-lang={$options.titleLanguage}
            on:dblclick={() => nameRow(item)}
            on:keydown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                nameRow(item);
              }
            }}
          >
            {getItemTitle(item)}
          </button>
          {/key}
          {#if item.id === placingId}
            <span class="flex flex-col gap-0.5 shrink-0" data-share-hide>
              <button class="btn btn-xs btn-square btn-outline btn-primary" aria-label="Move up" data-rank-up on:click|stopPropagation={() => nudge(-1)}>&#9650;</button>
              <button class="btn btn-xs btn-square btn-outline btn-primary" aria-label="Move down" data-rank-down on:click|stopPropagation={() => nudge(1)}>&#9660;</button>
            </span>
          {/if}
        </li>
      {/each}

      <!-- A click on a row means "in front of this one", so nothing else could
           mean "last" - for placing and for click-to-add alike. -->
      {#if showLast}
        <!-- svelte-ignore a11y-click-events-have-key-events a11y-no-noninteractive-element-interactions
             It stands in for the list's bottom padding (no gap above it, the
             same 32px), so the blank under the last show is the same with the
             pop-up open; its insert bar sits where the gap above a row's would. -->
        <li class="!mt-0 h-8 cursor-pointer relative before:content-[''] before:absolute before:inset-x-1 before:top-[2px] before:h-1 before:rounded-full before:bg-primary before:opacity-0 hover:before:opacity-100" data-place-last data-share-hide title={clickToAdd ? 'Add it last' : 'Put it last'} on:click={placeLast}></li>
      {/if}

      <!-- Placeholder at end -->
      {#if placeholder === list.length}
        <li class="h-3 bg-primary/40 rounded transition-all"></li>
      {/if}
    </ul>
  {/if}
</aside>

<!-- Slide-in tab to restore the sidebar when collapsed (mobile only) -->
{#if collapsed}
  <button
    class="sm:hidden fixed z-30 right-0 top-1/2 -translate-y-1/2 bg-base-200 rounded-r px-3 py-6 shadow flex items-center justify-center"
    style="min-width: 44px;"
    on:click={showSidebar}
    title="Show My List"
    aria-label="Show My List"
  >
    <svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
      <path stroke-linecap="round" stroke-linejoin="round" d="M15 19l-7-7 7-7" />
    </svg>
  </button>
{/if}



