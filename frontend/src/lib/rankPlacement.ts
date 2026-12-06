// Pure reorder helpers shared by every ranked list - Randomize's Watched rail
// and Home's My List, and the expanded ranking both open - so a show is placed
// and dragged the same way everywhere.

/**
 * Move the item at `from` so it ends up in front of what is now at `to`
 * (`to === list.length` means "last"). Returns the new array, or null when
 * nothing would change - callers skip the save then.
 */
export function moveIndex<T>(list: T[], from: number, to: number): T[] | null {
  if (from < 0 || from >= list.length || to < 0 || to > list.length) return null;
  const dest = from < to ? to - 1 : to;
  if (dest === from) return null;
  const out = [...list];
  const [item] = out.splice(from, 1);
  out.splice(dest, 0, item);
  return out;
}

/** The `to` for moveIndex that shifts index `i` one place up (d < 0) or down. */
export function nudgeTarget(i: number, d: number, length: number): number | null {
  if (d < 0 && i > 0) return i - 1;
  if (d > 0 && i < length - 1) return i + 2;
  return null;
}

/**
 * A new array with `item` in front of what is now at `index` - 0 is the top,
 * `list.length` the bottom. Out-of-range indexes clamp to those two ends.
 */
export function insertAt<T>(list: T[], item: T, index: number): T[] {
  const at = Math.max(0, Math.min(list.length, index));
  return [...list.slice(0, at), item, ...list.slice(at)];
}
