/**
 * `fn` over every item with at most `limit` running at once; results in input
 * order. A pool rather than `Promise.all` over everything, so a cold walk
 * reaches Jellyfin or Sonarr at a steady rate instead of all at once.
 */
export async function mapLimit<T, R>(items: T[], limit: number, fn: (t: T) => Promise<R>): Promise<R[]> {
  const out: R[] = new Array(items.length);
  let next = 0;
  const workers = Array.from({ length: Math.min(limit, items.length) }, async () => {
    while (next < items.length) {
      const i = next++;
      out[i] = await fn(items[i]);
    }
  });
  await Promise.all(workers);
  return out;
}
