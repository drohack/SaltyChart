// Saves of a ranked list: My List on Home (PUT /api/list, the whole season)
// and the Watched order on Randomize (PATCH /api/list/rank). Each one replaces
// what the server holds, so only the latest matters - and two in flight could
// land in either order, leaving the server on an order the screen no longer
// shows. Each queued value carries everything its send needs (the season it
// was made in included), so a save that straddles a season change still goes
// to the season it belongs to.
//
// Debounced because a held arrow key repeats ~30/s, against production's
// 120/min per-IP limit that the whole group shares on one connection.

export interface SaveQueue<T> {
  /** Save `value` once the delay passes with nothing newer queued. */
  queue(value: T): void;
  /** Send a waiting save now; resolves once nothing is in flight or waiting. */
  flush(): Promise<void>;
  /** Forget a waiting save (one in flight still finishes). */
  drop(): void;
}

export function createSaveQueue<T>(send: (value: T) => Promise<void>, delayMs = 400): SaveQueue<T> {
  let pending: { value: T } | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;
  let inFlight: Promise<void> | null = null;

  function stopTimer() {
    if (timer) clearTimeout(timer);
    timer = null;
  }

  async function flush(): Promise<void> {
    stopTimer();
    while (inFlight) await inFlight;
    if (!pending) return;
    const { value } = pending;
    pending = null;
    inFlight = send(value).catch((err) => {
      // The caller's send reports its own failures; this only keeps one
      // that threw from stopping every save after it.
      console.error('[saveQueue] a save threw', err);
    });
    try {
      await inFlight;
    } finally {
      inFlight = null;
    }
    // Queued while that one was in flight: it has waited long enough.
    if (pending) await flush();
  }

  return {
    queue(value: T) {
      pending = { value };
      stopTimer();
      timer = setTimeout(() => void flush(), delayMs);
    },
    flush,
    drop() {
      pending = null;
      stopTimer();
    },
  };
}
