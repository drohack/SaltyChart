<script lang="ts">
  import { options } from '../stores/options';
  import { createEventDispatcher, afterUpdate } from 'svelte';
  import { moveIndex, nudgeTarget } from '../lib/rankPlacement';
  import { displayTitle } from '../lib/titles';
  import PlacingArrows from './PlacingArrows.svelte';
  import { createClickPair, DOUBLE_CLICK_MS } from '../lib/singleClick';

  /**
   * An extremely light-weight sidebar that lets the user rank their watched
   * series.  It supports intra-list drag-and-drop (same behaviour as the main
   * My-List sidebar) but does NOT allow dropping in items from the grid.
   */

  export let list: any[] = [];
  /** Id of the just-watched show being placed, or null. */
  export let placingId: number | null = null;
  /** An unwatched show is open in the pane: a click on a row ranks it above that row (`rankat`), as Home's My List adds the open show. */
  export let clickToRank = false;
  /** That open show, drawn where a click will rank it. */
  export let openShow: any = null;
  const dispatch = createEventDispatcher();
  /** A click on a row puts a show somewhere: the one being placed, or the open one. */
  $: picking = placingId != null || clickToRank;

  // Placement without a long drag - arrows, or click the row it should
  // take the place of. Both go through move(), so they save like a drag does.
  // An arrow press moves the row out from under the mouse, so the next click of
  // a repeated press landed on whichever show slid into its place (and two of
  // them made a double-click, which opened that show). The list is scrolled by
  // the distance the row moved, so the arrows stay under the pointer; where the
  // list can't scroll (its very top or bottom), clicks on other rows are
  // ignored for a moment instead.
  let anchorTop: number | null = null;
  let lastNudgeAt = 0;
  const NUDGE_GUARD_MS = 500;
  // A click acts at once - a pick moves the placed show, a click-to-rank draws
  // the open show where it goes - and the second click of a double-click takes
  // it back and opens the first click's show instead (lib/singleClick.ts).
  const clicks = createClickPair<any>();
  /** Where the open show is drawn before it is ranked: shown at once, ranked once a double-click is ruled out. */
  let preview: number | null = null;
  let rankTimer: ReturnType<typeof setTimeout> | null = null;
  function cancelPreview() {
    if (rankTimer) clearTimeout(rankTimer);
    rankTimer = null;
    preview = null;
  }
  // A double-click opening a watched show, a closed pane, Rank it: whatever
  // ends click-to-rank drops a ranking not yet made.
  $: if (!clickToRank) cancelPreview();
  function rankAt(at: number) {
    cancelPreview();
    preview = at;
    rankTimer = setTimeout(() => {
      rankTimer = null;
      preview = null;
      dispatch('rankat', at);
    }, DOUBLE_CLICK_MS);
  }

  /** A click on a row, or on the drawn open show (`item` null). */
  function rowClicked(e: MouseEvent, item: any | null) {
    if (e.detail > 1) {
      const first = clicks.second();
      if (first) dispatch('view', first);
      return;
    }
    if (item == null) return;
    // A repeated arrow press that landed on the show which slid into its place.
    if (Date.now() - lastNudgeAt < NUDGE_GUARD_MS) return;
    const at = list.findIndex((it) => it.id === item.id);
    if (clickToRank && at !== -1) {
      rankAt(at);
      clicks.first(item);
    } else if (placingId != null && item.id !== placingId && at !== -1) {
      const before = list;
      placeAt(at);
      clicks.first(item, () => {
        list = before;
        dispatch('update', list.map((it) => it.id));
      });
    } else {
      clicks.first(item);
    }
  }
  export function nudge(d: number) {
    const i = list.findIndex((it) => it.id === placingId);
    if (i === -1) return;
    lastNudgeAt = Date.now();
    const to = nudgeTarget(i, d, list.length);
    // At either end nothing moves and afterUpdate never consumes the anchor,
    // so setting it anyway left a stale one that skewed the next placement.
    if (to == null) return;
    anchorTop = (listEl?.querySelector('[data-placing]') as HTMLElement | null)?.getBoundingClientRect().top ?? null;
    move(i, to);
  }
  function placeLast() {
    if (clickToRank) {
      rankAt(list.length);
      return;
    }
    const i = list.findIndex((it) => it.id === placingId);
    if (i === -1 || i === list.length - 1) return;
    if (Date.now() - lastNudgeAt < NUDGE_GUARD_MS) return;
    lastNudgeAt = Date.now();
    move(i, list.length);
  }
  function placeAt(target: number) {
    const i = list.findIndex((it) => it.id === placingId);
    if (i === -1 || target === i) return;
    lastNudgeAt = Date.now(); // a double-click is one pick, not two
    move(i, target);
  }
  // Keep the row being placed in view when the arrows or a click move it -
  // never during a drag, or this snaps the list back against the drag's own
  // edge auto-scroll and the row can never be dragged off screen.
  let lastPlacingIdx = -1;
  afterUpdate(() => {
    const idx = placingId == null ? -1 : list.findIndex((it) => it.id === placingId);
    if (idx === lastPlacingIdx) return;
    lastPlacingIdx = idx;
    if (anchorTop != null) {
      const el = listEl?.querySelector('[data-placing]') as HTMLElement | null;
      if (el) listEl.scrollTop += el.getBoundingClientRect().top - anchorTop;
      anchorTop = null;
      return;
    }
    if (idx === -1 || dragIdx !== -1 || isTouchDragging) return;
    const el = listEl?.querySelector('[data-placing]') as HTMLElement | null;
    if (!el) return;
    const r = el.getBoundingClientRect(), L = listEl.getBoundingClientRect();
    if (r.top < L.top + 8 || r.bottom > L.bottom - 8) listEl.scrollTop += r.top - L.top - L.height / 2;
  });

  // Index of the item currently being dragged; -1 when none.
  let dragIdx: number = -1;

  // Placeholder insertion index while dragging (0 ... list.length).  -1 = none.
  let placeholder: number = -1;

  // Reference to the <ul> so we can scroll while dragging near edges.
  let listEl: HTMLUListElement;

  // How many pixels from the top/bottom of the list should auto-scroll kick in
  // while dragging.
  const EDGE_PX = 32;
  let scrollInterval: any = null;

  function startAutoScroll(dir: number) {
    stopAutoScroll();
    if (!dir) return;
    scrollInterval = setInterval(() => {
      if (listEl) listEl.scrollTop += dir * 10;
    }, 16);
  }

  function stopAutoScroll() {
    if (scrollInterval) clearInterval(scrollInterval);
    scrollInterval = null;
  }

  /**
   * Move an item inside the list and emit the new order to the parent.
   */
  function move(from: number, to: number) {
    const updated = moveIndex(list, from, to);
    if (!updated) return;
    list = updated;

    // Notify parent with the *ordered* array of IDs so it can persist.
    dispatch('update', list.map((it) => it.id));
  }

  /**
   * Calculate whether we should show the placeholder before or after the given
   * list element based on the cursor Y position.
   */
  function calcPlaceholder(target: HTMLElement, clientY: number, idx: number): number {
    const rect = target.getBoundingClientRect();
    const mid = rect.top + rect.height / 2;
    return clientY < mid ? idx : idx + 1;
  }

  // Touch event handling for mobile drag-and-drop
  let touchStartY = 0;
  let touchStartX = 0;  // Track X coordinate for movement threshold
  let touchStartIdx = -1;
  let isTouchDragging = false;
  let longPressTimer: number | null = null;  // Timer for long-press detection
  const LONG_PRESS_DELAY = 500;  // 500ms to trigger drag
  const MOVEMENT_THRESHOLD = 10;  // 10px movement cancels drag intent

  function handleTouchStart(e: TouchEvent, idx: number) {
    // Clear any existing timer first (safety measure)
    if (longPressTimer !== null) {
      window.clearTimeout(longPressTimer);
      longPressTimer = null;
    }

    // Reset drag state (safety measure in case previous touch didn't clean up properly)
    isTouchDragging = false;
    dragIdx = -1;
    placeholder = -1;

    const touch = e.touches[0];
    touchStartY = touch.clientY;
    touchStartX = touch.clientX;
    touchStartIdx = idx;

    // Start long-press timer
    longPressTimer = window.setTimeout(() => {
      // After delay, activate drag mode
      isTouchDragging = true;
      dragIdx = idx;
      longPressTimer = null;

      // Optional: Haptic feedback (if supported)
      if (navigator.vibrate) {
        navigator.vibrate(50);  // 50ms vibration
      }
    }, LONG_PRESS_DELAY);
  }

  function handleTouchMove(e: TouchEvent) {
    const touch = e.touches[0];

    // If drag hasn't started yet, check if we should cancel or continue waiting
    if (!isTouchDragging && longPressTimer !== null) {
      const deltaX = Math.abs(touch.clientX - touchStartX);
      const deltaY = Math.abs(touch.clientY - touchStartY);

      // If user moves more than threshold, they're trying to scroll - cancel drag timer
      if (deltaX > MOVEMENT_THRESHOLD || deltaY > MOVEMENT_THRESHOLD) {
        window.clearTimeout(longPressTimer);
        longPressTimer = null;
        return;  // Allow normal scrolling
      }

      // Still within threshold, waiting for long-press timer
      return;
    }

    // Drag mode is active - proceed with drag logic
    if (!isTouchDragging) return;

    // Prevent default to stop scrolling while dragging
    e.preventDefault();

    // Find which element the touch is currently over
    const elementUnderTouch = document.elementFromPoint(touch.clientX, touch.clientY);

    if (elementUnderTouch) {
      // Find the closest list item (li) element
      const targetLi = elementUnderTouch.closest('li[draggable="true"]');

      if (targetLi && listEl) {
        // Find the index of this list item
        const listItems = Array.from(listEl.querySelectorAll('li[draggable="true"]'));
        const targetIdx = listItems.indexOf(targetLi as HTMLLIElement);

        if (targetIdx !== -1) {
          // Calculate placeholder relative to the item being dragged over
          placeholder = calcPlaceholder(targetLi as HTMLElement, touch.clientY, targetIdx);
        }
      }
    }

    // Handle auto-scroll on touch
    if (listEl) {
      const rect = listEl.getBoundingClientRect();
      const y = touch.clientY;
      let dir = 0;
      if (y < rect.top + EDGE_PX) dir = -1;
      else if (y > rect.bottom - EDGE_PX) dir = 1;
      startAutoScroll(dir);
    }
  }

  function handleTouchEnd(e: TouchEvent) {
    // Cancel long-press timer if still pending
    if (longPressTimer !== null) {
      window.clearTimeout(longPressTimer);
      longPressTimer = null;
    }

    // If drag wasn't active, this was just a tap/scroll - do nothing
    if (!isTouchDragging) return;

    e.preventDefault();

    if (placeholder !== -1) {
      move(touchStartIdx, placeholder);
    }

    isTouchDragging = false;
    dragIdx = -1;
    placeholder = -1;
    stopAutoScroll();
  }
</script>

<aside
  class="flex flex-col h-full w-full lg:max-h-[calc(100dvh-132px)]"
>
  {#if list.length}
    <div class="flex items-center justify-between gap-2 mb-2">
      <h3 class="text-lg font-bold text-center md:text-left">Watched <span class="text-xs font-normal opacity-60">{list.length} ranked</span></h3>
      <!-- The one way into the expanded ranking (desktop only). -->
      <button type="button" class="hidden lg:inline-flex btn btn-xs btn-outline normal-case shrink-0"
        data-rank-expand on:click={() => dispatch('expand')}>Expand ranking</button>
    </div>
    {#if placingId != null}
      <p class="text-xs mb-2 text-primary">Rough spot for now: click the show it beats, or use the arrows.</p>
    {:else if clickToRank}
      <p class="text-xs mb-2 text-base-content/70" data-click-to-rank-hint>Click a show to rank this one above it.</p>
    {/if}
    <ul
      class="flex-1 flex flex-col gap-1 overflow-y-auto pt-1 pb-8 pr-1"
      bind:this={listEl}
      on:dragover={(e) => {
        e.preventDefault();
        if (e.dataTransfer) e.dataTransfer.dropEffect = 'move';
      }}
      on:drop={(e) => {
        e.preventDefault();
        const dest = placeholder === -1 ? list.length : placeholder;
        if (dragIdx !== -1) move(dragIdx, dest);
        dragIdx = -1;
        placeholder = -1;
      }}
    >
      {#each list as item, i (item.id)}
        {#if preview === i && openShow}
          <!-- svelte-ignore a11y-click-events-have-key-events a11y-no-noninteractive-element-interactions -->
          <li data-rank-preview class="pl-3 pr-1 py-0.5 rounded text-sm shadow flex items-center gap-2 w-full ring-2 ring-inset ring-primary bg-primary/20"
            on:click={(e) => rowClicked(e, null)}>
            <span class="w-5 shrink-0"></span>
            <span class="w-5 text-right text-xs opacity-60 tabular-nums shrink-0">{i + 1}</span>
            <img src={openShow.coverImage?.small ?? openShow.coverImage?.medium ?? openShow.coverImage?.large}
              alt="" class="w-10 h-14 object-cover rounded shrink-0" />
            <span class="flex-1 min-w-0 line-clamp-2 break-words">{displayTitle(openShow, $options.titleLanguage)}</span>
          </li>
        {/if}
        <!-- Placeholder before -->
        {#if placeholder === i}
          <li class="shrink-0 h-1 my-0.5 mx-1 bg-primary rounded-full shadow-[0_0_6px_0] shadow-primary"></li>
        {/if}

        <!-- svelte-ignore a11y-click-events-have-key-events a11y-no-noninteractive-element-interactions -->
        <li
          data-rank-row={item.id}
          data-placing={item.id === placingId ? '' : undefined}
          class={`group pl-3 pr-1 py-0.5 rounded text-sm shadow flex items-center gap-2 bg-base-100 w-full ${item.id === placingId ? 'ring-2 ring-inset ring-primary bg-primary/20' : picking ? "cursor-pointer relative before:content-[''] before:absolute before:inset-x-1 before:-top-[4px] before:h-1 before:rounded-full before:bg-primary before:opacity-0 hover:before:opacity-100" : 'cursor-grab'} ${dragIdx === i && placeholder !== -1 ? 'invisible' : ''}`}
          on:click={(e) => rowClicked(e, item)}
          class:opacity-50={dragIdx === i}
          class:scale-105={isTouchDragging && dragIdx === i}
          draggable="true"
          on:dragstart={() => (dragIdx = i)}
          on:dragend={() => {
            dragIdx = -1;
            placeholder = -1;
            stopAutoScroll();
          }}
          on:dragover={(e) => {
            e.preventDefault();
            if (e.dataTransfer) e.dataTransfer.dropEffect = 'move';
            // currentTarget is always an HTMLElement in this context
            placeholder = calcPlaceholder(e.currentTarget, e.clientY, i);

            // auto-scroll near edges
            if (listEl) {
              const r = listEl.getBoundingClientRect();
              const y = e.clientY;
              let dir = 0;
              if (y < r.top + EDGE_PX) dir = -1;
              else if (y > r.bottom - EDGE_PX) dir = 1;
              startAutoScroll(dir);
            }
          }}
          on:drop={(e) => {
            e.preventDefault();
            if (placeholder !== -1) move(dragIdx, placeholder);
            dragIdx = -1;
            placeholder = -1;
          }}
          on:touchstart={(e) => handleTouchStart(e, i)}
          on:touchmove={handleTouchMove}
          on:touchend={handleTouchEnd}
        >
          <!-- Drag handle icon -->
          <svg
            xmlns="http://www.w3.org/2000/svg"
            viewBox="0 0 24 24"
            fill="currentColor"
            class="w-5 h-5 opacity-60 shrink-0 md:p-0 p-2 -m-2"
            aria-labelledby="drag-title-{item.id}"
            role="img"
          >
            <title id="drag-title-{item.id}">Drag handle</title>
            <path d="M10 4a2 2 0 11-4 0 2 2 0 014 0zm0 8a2 2 0 11-4 0 2 2 0 014 0zm-2 8a2 2 0 100-4 2 2 0 000 4zm8-16a2 2 0 114 0 2 2 0 01-4 0zm0 8a2 2 0 114 0 2 2 0 01-4 0zm2 8a2 2 0 100-4 2 2 0 000 4z" />
          </svg>

          <span class="w-5 text-right text-xs opacity-60 tabular-nums shrink-0">{i + 1 + (preview != null && openShow && i >= preview ? 1 : 0)}</span>
          <!-- Cover image -->
          <img
            src={item.coverImage?.small ?? item.coverImage?.medium ?? item.coverImage?.large}
            alt=""
            class="w-10 h-14 object-cover rounded shrink-0 md:pointer-events-auto pointer-events-none"
            loading="lazy"
          />

          <span
            class="flex-1 min-w-0 line-clamp-2 break-words"
            title={displayTitle(item, $options.titleLanguage)}
            data-lang={$options.titleLanguage}
            >{displayTitle(item, $options.titleLanguage)}</span
          >

          {#if item.id === placingId}
            <PlacingArrows on:nudge={(e) => nudge(e.detail)} />
          {:else if !picking}<!-- no X on other rows while ranking: its click would be a pick too -->
          <!-- Unwatch button appears on hover -->
          <button
            class="ml-auto opacity-0 group-hover:opacity-100 transition-opacity btn btn-xs btn-circle btn-ghost"
            on:click={() => dispatch('unwatch', item.id)}
            aria-label="Mark as unwatched"
          >&#10005;</button>
          {/if}
        </li>
      {/each}

      {#if preview === list.length && openShow}
        <!-- svelte-ignore a11y-click-events-have-key-events a11y-no-noninteractive-element-interactions -->
        <li data-rank-preview class="pl-3 pr-1 py-0.5 rounded text-sm shadow flex items-center gap-2 w-full ring-2 ring-inset ring-primary bg-primary/20"
          on:click={(e) => rowClicked(e, null)}>
          <span class="w-5 shrink-0"></span>
          <span class="w-5 text-right text-xs opacity-60 tabular-nums shrink-0">{list.length + 1}</span>
          <img src={openShow.coverImage?.small ?? openShow.coverImage?.medium ?? openShow.coverImage?.large}
            alt="" class="w-10 h-14 object-cover rounded shrink-0" />
          <span class="flex-1 min-w-0 line-clamp-2 break-words">{displayTitle(openShow, $options.titleLanguage)}</span>
        </li>
      {/if}
      <!-- Placeholder at end -->
      {#if picking}
        <!-- svelte-ignore a11y-click-events-have-key-events a11y-no-noninteractive-element-interactions -->
        <li class="shrink-0 h-12 cursor-pointer relative before:content-[''] before:absolute before:inset-x-1 before:-top-[4px] before:h-1 before:rounded-full before:bg-primary before:opacity-0 hover:before:opacity-100"
          data-place-last title={clickToRank ? 'Rank it last' : 'Put it last'} on:click={placeLast}></li>
      {/if}
      {#if placeholder === list.length}
        <li class="shrink-0 h-1 my-0.5 mx-1 bg-primary rounded-full shadow-[0_0_6px_0] shadow-primary"></li>
      {/if}
    </ul>
  {/if}
</aside>
