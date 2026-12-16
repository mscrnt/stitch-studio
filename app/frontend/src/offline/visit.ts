/**
 * One person's time with one library in this window.
 *
 * Questions, late messages and delayed saves belong to the visit in which they began. It ends whenever somebody
 * signs in or out, here or in another window, when the server ends the sign-in, and when the library was restored from
 * a backup. From that moment the old one can ask nothing, say nothing and save nothing, although its code may still be
 * running. If the same person signs in again on top of the page, what they typed stays, but that is a new visit.
 * Losing the connection ends nothing.
 * The browser sends the session of whoever is signed in by then, so requests also name their visit, and the server
 * refuses them if it has another person or library.
 */
export interface Visit {
  readonly user: string | null;
  readonly library: string | null;
  /** Stays the same while only the library changes: the person keeps their page. */
  readonly person: number;
}

let now: Visit = { user: null, library: null, person: 0 };
let shown = now;
/** The server ended the sign-in, and nobody has signed in since. */
let over = false;
const listeners = new Set<() => void>();

export const currentVisit = (): Visit => now;
export const isCurrent = (visit: Visit): boolean => visit === now && !over;

const change = (user: string | null, library: string | null): void => {
  now = { user, library, person: now.person + (user === now.user ? 0 : 1) };
  listeners.forEach(listener => listener());
};

/** This person is signed in, or nobody is. Confirming that again changes nothing, unless the visit was over. */
export function beginVisit(user: string | null, of: string | null): void {
  const library = user && of;   // without an account there is none to speak of
  if (!over && user === now.user && library === now.library) return;
  over = false;
  change(user, library);
}

/** The library was restored. That does not sign anybody in. */
export function changeLibrary(of: string | null): void {
  const library = now.user && of;
  if (library !== now.library) change(now.user, library);
}

/** The server no longer accepts the sign-in, or there is a new one. The next one begins a visit of its own. */
export function endVisit(): void {
  if (over) return;
  over = true;
  listeners.forEach(listener => listener());
}
export const visitIsOver = (): boolean => over;

/** The visit that the pages on the screen are from. They are a moment behind when a new one begins. */
export const shownVisit = (): Visit => shown;
export const showVisit = (visit: Visit): void => { shown = visit; };

export const onVisitEnd = (listener: () => void): (() => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};

export const visitHeaders = ({ user, library }: Visit): Record<string, string> =>
  ({ ...(user ? { 'X-Stitch-User': user } : {}), ...(library ? { 'X-Stitch-Library': library } : {}) });
