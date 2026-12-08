// A row in a ranked list where a click places a show and a double-click opens
// that row's show. A double-click starts with a click, so opening a show must
// not leave the first click's move behind. Two ways to keep that true:
// `createSingleClick` (My List) holds the click until a double-click is ruled
// out; `createClickPair` (the Watched rail, the expanded ranking) acts at once
// and lets the double-click take it back. Unit-tested in
// tests/singleClick.test.ts.

export const DOUBLE_CLICK_MS = 300;

export function createSingleClick(ms = DOUBLE_CLICK_MS) {
  let timer: ReturnType<typeof setTimeout> | null = null;
  const cancel = () => {
    if (timer) clearTimeout(timer);
    timer = null;
  };
  return {
    /** Run `fn` after `ms` unless another click or `cancel` comes first. `detail` is the event's click count; the second click of a double-click is ignored. */
    click(detail: number, fn: () => void) {
      if (detail > 1) return;
      cancel();
      timer = setTimeout(() => {
        timer = null;
        fn();
      }, ms);
    },
    /** Call from the double-click handler. */
    cancel,
  };
}

/**
 * The other way round, for a click whose result can be shown at once: the
 * click acts immediately and records how to take itself back; the second
 * click of a double-click (`detail` 2) calls `second()`, which undoes the first
 * and returns the show it was on, for the double-click to open. Waiting out
 * the double-click time before acting made every click feel slow.
 */
export function createClickPair<T>(ms = DOUBLE_CLICK_MS) {
  let first: { at: number; item: T; undo?: () => void } | null = null;
  return {
    first(item: T, undo?: () => void) {
      first = { at: Date.now(), item, undo };
    },
    second(): T | null {
      const f = first;
      first = null;
      if (!f || Date.now() - f.at > ms) return null;
      f.undo?.();
      return f.item;
    },
  };
}
