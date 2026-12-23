import {browserStorage} from '../utils/preview.mjs';
/**
 * The person's own choices for their screens (app/backend/app/projects/preferences.py): which menu sections they see,
 * and how large working steps read. Never a permission, and never a way to turn something on.
 *
 * Reading works without a connection, from a copy kept under this person's name and library, which signing out removes
 * (offline/session.ts forgets every stitch_project_v1 key of the person). Changing them needs the server: a change is
 * shown as saved only once it answers, and nothing waits on this device to be sent later.
 */
import { useCallback, useEffect, useSyncExternalStore } from 'react';
import { authHeaders } from '../utils/api.js';
import { isCurrent, type Visit, visitHeaders } from '../offline/visit.ts';

export const HIDEABLE = ['projects', 'recipes', 'community', 'inventory', 'shared', 'timeline', 'stats', 'help'] as const;
export type Section = typeof HIDEABLE[number];
// ST-164: 'library' is My Library, where sign-in opens unless somebody chose another start page; 'resume' is where one
// left off, only ever a choice (app/backend/app/db/versions/v0044_library_start.sql).
export const START_PAGES = ['library', 'resume', 'home', ...HIDEABLE] as const;
export type StartPage = typeof START_PAGES[number];
export interface Preferences { schema: 1; version: number; hidden: Section[]; reading_scale: number; start_page?: StartPage }
export const DEFAULTS: Preferences = { schema: 1, version: 0, hidden: [], reading_scale: 1, start_page: 'library' };
export const SCALES = [0.8, 1, 1.25, 1.5, 2, 2.5];

const cacheKey = (user: string, library: string | null) => `stitch_project_v1:${encodeURIComponent(user)}:preferences:${library ?? ''}`;

function valid(value: unknown): value is Preferences {
  const item = value as Preferences | null;
  return Boolean(item) && item!.schema === 1 && Number.isInteger(item!.version) && Array.isArray(item!.hidden)
    && item!.hidden.every(key => (HIDEABLE as readonly string[]).includes(key)) && typeof item!.reading_scale === 'number'
    && (item!.start_page === undefined || START_PAGES.includes(item!.start_page));
}

function cached(user: string, library: string | null): Preferences | null {
  try {
    const value: unknown = JSON.parse(browserStorage().getItem(cacheKey(user, library)) ?? 'null');
    return valid(value) ? value : null;
  } catch { return null; }
}

function keep(user: string, library: string | null, value: Preferences): void {
  try { browserStorage().setItem(cacheKey(user, library), JSON.stringify(value)); } catch { /* only a convenience */ }
}

// One shared state per window, for the visit that it is about. `confirmed` is the newest version that the server has
// answered with in this visit: within one library versions only grow, so an answer with a lower one is older news.
let state: { visit: Visit | null; value: Preferences; known: boolean; confirmed: number } = { visit: null, value: DEFAULTS, known: false, confirmed: -1 };
const listeners = new Set<() => void>();
const set = (next: typeof state) => { state = next; listeners.forEach(listener => listener()); };
const subscribe = (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; };

export class PreferenceError extends Error {
  code: string; current?: Preferences;
  constructor(code: string, current?: Preferences) { super(code); this.code = code; this.current = current; }
}

async function call(visit: Visit, init: RequestInit = {}): Promise<Preferences> {
  let response: Response;
  try {
    response = await fetch('/api/me/preferences', {
      ...init, credentials: 'include', signal: AbortSignal.timeout(15_000),
      headers: { ...authHeaders(), ...visitHeaders(visit), 'Content-Type': 'application/json', ...init.headers },
    });
  } catch { throw new PreferenceError('unreachable'); }
  const body = await response.json().catch(() => null) as { detail?: { code?: string; current?: Preferences } } & Preferences | null;
  if (!isCurrent(visit)) throw new PreferenceError('visit_over');
  if (!response.ok) throw new PreferenceError(body?.detail?.code ?? `http_${response.status}`, body?.detail?.current);
  if (!valid(body)) throw new PreferenceError('invalid_answer');
  return { schema: 1, version: body.version, hidden: body.hidden, reading_scale: body.reading_scale, start_page: body.start_page ?? 'library' };
}

/**
 * What the server answered, if it is still news: for this visit, and not older than an answer already taken. A read
 * that was sent before a save can arrive after it, and must not bring the earlier choice back, here or in the copy.
 */
function accept(visit: Visit, value: Preferences): boolean {
  if (state.visit !== visit || !visit.user || value.version < state.confirmed) return false;
  keep(visit.user, visit.library, value);
  set({ visit, value, known: true, confirmed: value.version });
  return true;
}

/** Starts using the preferences of this visit: the kept copy at once, then the server's when it answers. */
export function followPreferences(visit: Visit): void {
  if (state.visit === visit) return;
  const user = visit.user;
  // Another visit, also of a restored library, starts again from what its server says.
  if (!user) { set({ visit, value: DEFAULTS, known: false, confirmed: -1 }); return; }
  const copy = cached(user, visit.library);
  set({ visit, value: copy ?? DEFAULTS, known: copy !== null, confirmed: -1 });
  call(visit).then(value => { accept(visit, value); }, () => undefined);   // offline: the copy, or the defaults, stay
}

/** What this window uses now: for the visit that it is about. */
export const preferencesNow = (visit: Visit): Preferences => (state.visit === visit ? state.value : DEFAULTS);

/** Saved when the server says so. A change made elsewhere since is reported, with what it is now. */
export async function savePreferences(visit: Visit, change: Partial<Pick<Preferences, 'hidden' | 'reading_scale' | 'start_page'>>): Promise<Preferences> {
  if (!visit.user) throw new PreferenceError('signed_out');
  const next = await call(visit, { method: 'PUT', body: JSON.stringify({ schema: 1, base_version: state.visit === visit ? state.value.version : 0, ...change }) })
    .catch((error: unknown) => {
      if (error instanceof PreferenceError && error.code === 'stale' && error.current) accept(visit, error.current);
      throw error;
    });
  accept(visit, next);
  return next;
}

export function usePreferences(visit: Visit) {
  useEffect(() => { followPreferences(visit); }, [visit]);
  const current = useSyncExternalStore(subscribe, () => state);
  const value = current.visit === visit ? current.value : DEFAULTS;
  const save = useCallback((change: Partial<Pick<Preferences, 'hidden' | 'reading_scale' | 'start_page'>>) => savePreferences(visit, change), [visit]);

  return { preferences: value, known: current.visit === visit && current.known, save };
}

/** A section is shown unless the person hid it. Hiding is all this can do: what the person may not use stays away regardless. */
export const isShown = (preferences: Preferences, key: string): boolean => !(preferences.hidden as string[]).includes(key);

/** Where sign-in opens and what the person hid, for resolving My Library. Offline, only this person's cached choice.
 * A late login result never navigates by itself. Without any answer: My Library. */
export async function loginStart(visit: Visit): Promise<{ start: StartPage; hidden: Section[] }> {
  try { const value = await call(visit); accept(visit, value); return { start: value.start_page ?? 'library', hidden: value.hidden }; }
  catch { /* offline copy/defaults remain */ }
  if (!isCurrent(visit)) return { start: 'library', hidden: [] };
  const known = state.visit === visit ? state.value : visit.user ? cached(visit.user, visit.library) : null;
  return { start: known?.start_page ?? 'library', hidden: known?.hidden ?? [] };
}

export async function loginStartPage(visit: Visit): Promise<StartPage> {
  return (await loginStart(visit)).start;
}
