/**
 * People who signed out while this browser could not remove their data.
 *
 * Only their own records may ever be removed: others who use this browser can have
 * unsent work in the same database. Until the removal succeeds, this note keeps the
 * door closed, and the removal is tried again on every start. It is kept outside of
 * the database, because the database is what just failed.
 */
const PREFIX = 'stitch_leaving_v1:';

/** `discard`: the person chose to give up unsent work. `spare`: nothing unsent was found, so anything that turns up stays. */
export type Leaving = 'discard' | 'spare';

const here = new Map<string, Leaving>();   // for browsers that refuse this storage as well

export const leaving = {
  of(user: string): Leaving | null {
    try {
      const note = localStorage.getItem(PREFIX + user);
      return note === 'discard' || note === 'spare' ? note : here.get(user) ?? null;
    } catch { return here.get(user) ?? null; }
  },
  note(user: string, how: Leaving): void {
    try { localStorage.setItem(PREFIX + user, how); } catch { here.set(user, how); }
  },
  done(user: string): void {
    here.delete(user);
    try { localStorage.removeItem(PREFIX + user); } catch { /* it was never stored */ }
  },
  everyone(): string[] {
    const found = new Set(here.keys());
    try { for (const key of Object.keys(localStorage)) if (key.startsWith(PREFIX)) found.add(key.slice(PREFIX.length)); } catch { /* only this window's */ }
    return [...found];
  },
};

const PENDING = 'stitch_sign_out_pending';
const MARK = 'stitch_sign_out_mark';
let markHere = '';   // for browsers that refuse this storage

/**
 * Tells answers from before a sign-out from later ones. The generation in the database does that
 * together with the removal, but not when the database could not be changed, or not be read.
 */
export const signOuts = {
  /** The server has not been told yet. It would still confirm the person who left. */
  pending(): boolean { try { return localStorage.getItem(PENDING) !== null; } catch { return false; } },
  setPending(on: boolean): void {
    try { if (on) localStorage.setItem(PENDING, '1'); else localStorage.removeItem(PENDING); } catch { /* the database has it too */ }
  },
  /** A random value that every sign-out replaces. It says nothing about who that was. */
  mark(): string { try { return localStorage.getItem(MARK) ?? markHere; } catch { return markHere; } },
  renew(): void {
    markHere = crypto.getRandomValues(new Uint32Array(2)).join('-');
    try { localStorage.setItem(MARK, markHere); } catch { /* only this window knows */ }
  },
};

/** What was known before the server was asked who is here. `generation` is null when the database could not say. */
export interface Asked { generation: number | null; mark: string }
/** Somebody signed out since then, or is doing so. */
export const overtaken = (asked: Asked): boolean => signOuts.pending() || signOuts.mark() !== asked.mark;
