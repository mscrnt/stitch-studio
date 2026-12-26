/** ST-167: the covers of Ravelry cards, for a member with their own Ravelry connection (Discovery.tsx shows them).
 *
 * A cover is asked of this server only (service.cover), never of a Ravelry image host, as a card comes near the
 * screen. At most `AT_ONCE` are on their way at a time; the rest wait in order, and a card that leaves before its turn
 * is taken out of the line, or its request is stopped. What came is kept in this browser's memory only, as an object
 * URL, within a budget that holds whatever the screen shows: at most `MOST_KEPT` pictures and `MOST_BYTES` together.
 * When a new one would pass it, the pictures of cards away from the screen are let go first, least lately seen
 * first: their card drops the picture and the URL is revoked, and the card asks again if the reader comes back to it.
 * A picture near the screen is never taken from its card. When only near cards hold pictures, no more is asked while
 * the kept and the asked would pass the count, and a picture that came but does not fit in the bytes is thrown away
 * and asked again once a card goes away from the screen. So the peak is the budget, with at most `AT_ONCE` answers on
 * their way besides. `reset` (another account, connection, view or page) stops and forgets everything; an answer that
 * comes after it is thrown away. Nothing is written anywhere.
 *
 * The server works on a few covers at once only, also on those whose card went away meanwhile, and says it is busy
 * (ravelry_busy) rather than keep more waiting. The cover it was busy for waits, `PAUSE` milliseconds and longer each
 * time, and is asked again, `MOST_TRIES` times in all; after that it fails as any other. ST-197: while it waits, nothing
 * behind it in the line is asked, so a cover keeps its place and the cards at the top of a list do not wait for those
 * below them. The server holds a place for a request the browser gave up until its work ends (up to some 12 seconds),
 * which the waits together outlast. */

export const AT_ONCE = 2;
export const MOST_KEPT = 12;
export const MOST_BYTES = 24 * 1024 * 1024;
export const PAUSE = 800;
export const MOST_TRIES = 5;
const isBusy = (problem: unknown) => (problem as { code?: unknown } | null)?.code === 'ravelry_busy';
const TYPES = new Set(['image/jpeg', 'image/png', 'image/webp']);

export interface Holder {
  /** The picture came: show it from this URL until `drop`. */
  shown(url: string): void;
  /** It could not be had. */
  failed(): void;
  /** It was let go to stay within the budget: forget the URL (it is revoked) and show the waiting box. */
  dropped(): void;
}

export interface Ask {
  /** Gets the picture; `signal` stops it. Resolves to the bytes and their type, or rejects. */
  (path: string, signal: AbortSignal): Promise<Blob>;
}

interface Kept { url: string; bytes: number; seen: number; near: boolean; holder: Holder }
interface Waiting { key: string; path: string; holder: Holder; control: AbortController; started: boolean; resting?: boolean }

export interface Covers {
  /** A card came near the screen: ask for its cover, unless it is already here or on its way. */
  want(key: string, path: string, holder: Holder): void;
  /** Whether the card is near the screen: one that is not may lose its turn, or later its picture. */
  near(key: string, near: boolean): void;
  /** The card went away: stop asking and let its picture go. */
  leave(key: string): void;
  reset(): void;
  /** For tests and the journey: what is kept and what is on its way. */
  stats(): { kept: number; bytes: number; running: number; waiting: number };
}

export function covers(ask: Ask, { atOnce = AT_ONCE, mostKept = MOST_KEPT, mostBytes = MOST_BYTES,
  make = (blob: Blob) => URL.createObjectURL(blob), revoke = (url: string) => URL.revokeObjectURL(url),
  later = (then: () => void, ms: number) => { setTimeout(then, ms); } } = {}): Covers {
  const kept = new Map<string, Kept>();
  let line: Waiting[] = [];
  let running = 0;
  let turn = 0;
  let clock = 0;
  const near = new Map<string, boolean>();
  const failed = new Set<string>();   // not asked again by itself until reset: no retry storm
  const tries = new Map<string, number>();   // how often the server was busy for a cover
  let full = false;   // a picture came that did not fit: nothing more is asked until a card goes away from the screen

  const release = (key: string, tell: boolean) => {
    const found = kept.get(key);
    if (!found) return;
    kept.delete(key);
    revoke(found.url);
    if (tell) found.holder.dropped();
  };
  const total = () => [...kept.values()].reduce((sum, one) => sum + one.bytes, 0);
  /** The picture of a card away from the screen that was seen least lately, if there is one. */
  const away = () => [...kept.entries()].filter(([, one]) => !one.near).sort((a, b) => a[1].seen - b[1].seen)[0]?.[0];
  /** Room for one more of `bytes`, letting go pictures away from the screen only. Whether there is. */
  const room = (bytes: number) => {
    while (kept.size + 1 > mostKept || total() + bytes > mostBytes) {
      const key = away();
      if (key === undefined) return false;   // all near the screen: none is let go
      release(key, true);
    }
    return true;
  };
  const next = () => {
    while (running < atOnce && !full) {
      const job = line.find(one => !one.started);
      if (!job || job.resting) return;   // the first in line waits for the server: none behind it goes first
      // Whatever is on its way is to be kept: never more asked than the count has room for.
      if (kept.size + running >= mostKept) {
        const key = away();
        if (key === undefined) return;   // asked once a card goes away from the screen (near, leave)
        release(key, true);
        continue;
      }
      job.started = true;
      running += 1;
      const mine = turn;
      let again = false;
      ask(job.path, job.control.signal).then(blob => {
        if (mine !== turn || job.control.signal.aborted || !line.includes(job)) return;
        if (!TYPES.has(blob.type) || blob.size > mostBytes) { failed.add(job.key); job.holder.failed(); return; }
        if (!room(blob.size)) { full = true; again = true; return; }   // thrown away; asked again when there is room
        const url = make(blob);
        kept.set(job.key, { url, bytes: blob.size, seen: ++clock, near: near.get(job.key) ?? true, holder: job.holder });
        job.holder.shown(url);
      }, problem => {
        if (mine !== turn || job.control.signal.aborted || !line.includes(job)) return;
        const tried = (tries.get(job.key) ?? 0) + 1;
        if (isBusy(problem) && tried < MOST_TRIES) {   // the server's places are taken: a pause, then this one first
          tries.set(job.key, tried);
          again = true;
          job.resting = true;
          later(() => { if (mine !== turn) return; job.resting = false; next(); }, PAUSE * tried);
          return;
        }
        failed.add(job.key);
        job.holder.failed();
      }).finally(() => {
        if (mine !== turn) return;
        running -= 1;
        if (again && line.includes(job)) job.started = false; else line = line.filter(one => one !== job);
        next();
      });
    }
  };
  const drop = (key: string) => {
    for (const job of line.filter(one => one.key === key)) {
      job.control.abort();
      if (!job.started) line = line.filter(one => one !== job);
    }
  };
  return {
    want(key, path, holder) {
      near.set(key, true);
      const found = kept.get(key);
      if (found) { found.seen = ++clock; found.near = true; found.holder = holder; holder.shown(found.url); return; }
      if (failed.has(key)) { holder.failed(); return; }
      if (line.some(one => one.key === key && !one.control.signal.aborted)) return;
      line.push({ key, path, holder, control: new AbortController(), started: false });
      next();
    },
    near(key, value) {
      near.set(key, value);
      const found = kept.get(key);
      if (found) { found.near = value; if (value) found.seen = ++clock; }
      if (!value) { drop(key); full = false; next(); }   // not near any more: its turn, or its request, is given up
    },
    leave(key) {
      near.delete(key);
      drop(key);
      release(key, false);
      full = false;
      next();
    },
    reset() {
      turn += 1;
      full = false;
      for (const job of line) job.control.abort();
      line = [];
      running = 0;
      for (const key of [...kept.keys()]) release(key, true);
      near.clear();
      failed.clear();
      tries.clear();
    },
    stats() {
      return { kept: kept.size, bytes: [...kept.values()].reduce((sum, one) => sum + one.bytes, 0), running, waiting: line.filter(one => !one.started).length };
    },
  };
}
