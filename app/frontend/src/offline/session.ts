import {browserStorage} from '../utils/preview.mjs';
/**
 * Who uses this browser, and whether the server can be reached.
 *
 * Offline, the app may continue as the person it remembers. That is access to
 * their own copies on this device and never counts as signing in: the server's
 * answer always wins, and a refusal is never covered up with local data.
 */
import { authHeaders, onRefusal } from '../utils/api.js';
import { readLegacy, type Legacy, type StoreProblem } from '../projects/sync.ts';
import { leaving, overtaken, signOuts, type Asked } from './leaving.ts';
import { StoreError, deviceStore, type Profile } from './store.ts';
import { beginVisit, changeLibrary, endVisit, visitIsOver } from './visit.ts';

/** A value that React components can follow with useSyncExternalStore. */
export class Signal<T extends object> {
  #value: T;
  #listeners = new Set<() => void>();
  constructor(value: T) { this.#value = value; }
  readonly get = (): T => this.#value;
  readonly subscribe = (listener: () => void): (() => void) => {
    this.#listeners.add(listener);
    return () => { this.#listeners.delete(listener); };
  };
  set(change: Partial<T>): void {
    const next = { ...this.#value, ...change };
    if ((Object.keys(next) as (keyof T)[]).every(key => next[key] === this.#value[key])) return;
    this.#value = next;
    this.#listeners.forEach(listener => listener());
  }
}

export interface Status {
  online: boolean;
  /** The server no longer accepts this person's sign-in. */
  ended: boolean;
  /** Storage failed outside of a project, for example while the person was being remembered. */
  storage: StoreProblem | null;
  unreadable: Legacy['unreadable'];
}
export const status = new Signal<Status>({ online: true, ended: false, storage: null, unreadable: [] });

export type SignInReason = 'change_password' | 'ended' | 'offline' | 'sign_out_pending' | 'not_cleared' | null;
export type Identity =
  | { kind: 'user'; user: Profile; local: boolean }
  | { kind: 'setup' }
  | { kind: 'sign_in'; reason: SignInReason; waiting: boolean };
export interface SignInNote { reason: SignInReason; waiting: boolean }

const noteStorage = (error: unknown) => {
  const problem = error instanceof StoreError ? error.problem : 'failed';
  if (problem !== 'signed_out') status.set({ storage: problem });
};

type Answer = { kind: 'ok'; data: unknown } | { kind: 'denied' } | { kind: 'unreachable' };

async function ask(path: string, init: RequestInit = {}, timeout = 8_000): Promise<Answer> {
  try {
    const response = await window.fetch(`/api${path}`, {
      credentials: 'include', cache: 'no-store', ...init, headers: { ...authHeaders() }, signal: AbortSignal.timeout(timeout),
    });
    if (response.status === 401 || response.status === 403) return { kind: 'denied' };
    // A proxy in front of a stopped server, or a hotel login page, is not an answer from Stitch Studio.
    if (!response.ok) return { kind: 'unreachable' };
    return { kind: 'ok', data: await response.json() };
  } catch {
    return { kind: 'unreachable' };
  }
}

const isProfile = (data: unknown): data is Profile => typeof (data as Profile | null)?.id === 'string' && typeof (data as Profile).username === 'string';

/** Signed in with a temporary password. Until it is replaced the server gives this person nothing, and neither does this device. */
const mustChange = (data: unknown): boolean => (data as { must_change_password?: boolean } | null)?.must_change_password === true;

// ── Signing out ────────────────────────────────────────────────────────────

/** End a server session that could not be ended while offline. True when nothing is left to do. */
export async function finishSignOut(): Promise<boolean> {
  const stored = await deviceStore.session().catch(() => null);
  if (!signOuts.pending() && !stored?.signOutPending) return true;
  if ((await ask('/auth/logout', { method: 'POST' })).kind !== 'ok') return false;
  signOuts.renew();   // whoever asked the server before this moment got an answer that no longer holds
  signOuts.setPending(false);
  await deviceStore.signOutFinished().catch(() => undefined);
  return true;
}

/**
 * Removes the person and their data from this browser. `waiting`: there is unsent work that nobody
 * has decided about, and nothing was changed. `failed`: the data could not be removed. The person
 * is signed out all the same, nobody else's data is touched, and the removal is tried again later.
 */
export async function leaveDevice(user: string, discard: boolean): Promise<'left' | 'waiting' | 'failed'> {
  let removed = true;
  try {
    if (!await deviceStore.purge(user, discard)) return 'waiting';
  } catch {
    removed = false;
    leaving.note(user, discard ? 'discard' : 'spare');
    deviceStore.leave(user);
  }
  signOuts.setPending(true);   // from here on neither a reload nor a late answer returns to the account
  signOuts.renew();
  forgetLocally(user);
  status.set({ ended: false, unreadable: [] });
  return removed ? 'left' : 'failed';
}

/** Ends the server session after that. Returns what the person still has to know. */
export async function endServerSession(): Promise<SignInReason> {
  const finished = await finishSignOut();
  if (!finished) again();
  return reasonFor(finished ? null : 'sign_out_pending');
}

/** Data that could not be removed is the first thing to say, for as long as that is so. */
const reasonFor = (reason: SignInReason): SignInReason => (leaving.everyone().length ? 'not_cleared' : reason);

/** Tries again to remove what was left behind. */
async function clearLeftovers(): Promise<void> {
  for (const user of leaving.everyone()) {
    // Unsent work that turned up after all is not removed. It waits for its owner, as after an expired sign-in.
    const removed = await deviceStore.purge(user, leaving.of(user) === 'discard', true).catch(() => null);
    if (removed === false) { await deviceStore.deny(user).then(() => leaving.done(user), () => undefined); }
  }
}

function forgetLocally(user: string): void {
  try {
    Object.keys(browserStorage())
      .filter(key => key.startsWith(`stitch_project_v1:${encodeURIComponent(user)}:`) || key.startsWith('knitting_app_resume_v1_')
        || key.startsWith('knitting_recipe_viewer_state_v1_') || key === 'knitting_token')
      .forEach(key => browserStorage().removeItem(key));
  } catch { /* blocked: then nothing was stored either */ }
}

// ── Signing in ─────────────────────────────────────────────────────────────

/** Moves work that an earlier version kept in browserStorage(). The old records go only after the new ones are stored. */
async function takeOverLegacy(user: string): Promise<void> {
  let legacy: Legacy;
  try { legacy = readLegacy(browserStorage(), user); } catch { return; }
  status.set({ unreadable: legacy.unreadable });
  if (!legacy.work.length) return;
  const taken = await deviceStore.takeOver(user, legacy.work);
  for (const key of taken) browserStorage().removeItem(key);
}

export function removeUnreadable(): void {
  for (const { key } of status.get().unreadable) { try { browserStorage().removeItem(key); } catch { /* stays listed next time */ } }
  status.set({ unreadable: [] });
}

/** Fresh sign-ins in this window. */
let signIns = 0;

/** The server confirmed this person. False when somebody signed out while its answer was on the way. */
export async function remember(user: Profile, since?: Asked): Promise<boolean> {
  if (since && overtaken(since)) return false;
  if (!since) {   // a fresh sign-in replaces the old session, and whatever was still under way in it
    signIns += 1;
    endVisit();
    signOuts.setPending(false);
  }
  status.set({ online: true, ended: false });
  try {
    if (!await deviceStore.begin(user, since)) return false;
    status.set({ storage: null });
    await takeOverLegacy(user.id);
  } catch (error) {
    if (since && overtaken(since)) return false;
    noteStorage(error);   // everything works online, with a visible warning
  }
  return true;
}

/** Finds out who is here: from the server if it answers, otherwise from this device. */
export async function identify(): Promise<Identity> {
  const before = current;
  await clearLeftovers();
  for (;;) {
    const stored = await deviceStore.session().catch(error => { noteStorage(error); return null; });
    if (!await finishSignOut()) { again(); return { kind: 'sign_in', reason: reasonFor('sign_out_pending'), waiting: false }; }
    const asked = { generation: stored?.generation ?? null, mark: signOuts.mark() };
    const setup = await ask('/setup/status');
    const me = setup.kind === 'unreachable' ? setup
      : setup.kind === 'ok' && (setup.data as { setup_required?: boolean }).setup_required ? null : await ask('/auth/me');
    if (me === null) { status.set({ online: true }); return { kind: 'setup' }; }
    const temporary = me.kind === 'ok' && mustChange(me.data);
    if (me.kind === 'ok' && !temporary && isProfile(me.data)) {
      if (await remember(me.data, asked)) return { kind: 'user', user: me.data, local: false };
      continue;   // signed out in another window while we asked
    }
    if (me.kind === 'denied' || temporary) {
      status.set({ online: true });
      if (!temporary) try { browserStorage().removeItem('knitting_token'); } catch { /* not stored */ }
      // Unless somebody signed in while this answer was on the way: it was about the session before that.
      if (stored?.user && current === before) await deviceStore.deny().catch(noteStorage);
      return { kind: 'sign_in', reason: temporary ? 'change_password' : reasonFor(stored?.user ? 'ended' : null), waiting: Boolean(stored?.waiting) };
    }
    status.set({ online: false });
    again();   // the browser only reports its own connection, not that the server is back
    const waiting = Boolean(stored?.waiting);
    if (!stored?.user || leaving.of(stored.user.id)) return { kind: 'sign_in', reason: reasonFor('offline'), waiting };
    if (stored.denied) return { kind: 'sign_in', reason: 'ended', waiting };
    try {
      const user = await deviceStore.resume();
      const kept = user ? await deviceStore.allKept(user.id) : [];
      if (user && kept.some(item => item.state === 'ready')) {
        await takeOverLegacy(user.id).catch(noteStorage);
        return { kind: 'user', user, local: true };
      }
    } catch (error) { noteStorage(error); }
    return { kind: 'sign_in', reason: 'offline', waiting };
  }
}

// ── Watching the connection ────────────────────────────────────────────────

const PROBE_DELAYS = [5_000, 10_000, 20_000, 30_000];
let current: string | null = null;
let probing: Promise<void> | null = null;
let timer: ReturnType<typeof setTimeout> | undefined;
let failures = 0;
/** The library was restored from a backup, and the pages still show what was there before. */
let restored = false;
let report: (identity: Identity) => void = () => undefined;
let returned: () => void = () => undefined;

/** The person whose work this window shows. Requests carry it, so the server can refuse a mix-up. */
export const currentUser = (): string | null => current;
export const setCurrentUser = (id: string | null): void => { current = id; beginVisit(id, deviceStore.library); };
deviceStore.watch(message => { if (message.topic === 'library') changeLibrary(deviceStore.library); });
onRefusal(() => void checkConnection());

/** Something went wrong with a request: find out whether it was the connection or the sign-in. */
export function checkConnection(): Promise<void> {
  probing ??= probe().finally(() => { probing = null; });
  return probing;
}

async function probe(): Promise<void> {
  clearTimeout(timer);
  if (current === null && !signOuts.pending() && status.get().online) return;
  const user = current;
  if (user === null) {
    const identity = await identify();   // plans the next attempt itself
    if (current === null) report(identity);
    return;
  }
  const before = await deviceStore.session().catch(() => null);
  const asked = { generation: before?.generation ?? null, mark: signOuts.mark() }, signIn = signIns;
  const me = await ask('/auth/me', {}, 6_000);
  if (current !== user) return;   // signed out or switched in the meantime
  if (signIn !== signIns) return probe();   // signed in again in the meantime: the answer is about the time before that
  if (me.kind === 'unreachable') { status.set({ online: false }); again(); return; }
  const { online, ended } = status.get(), wasOffline = !online;
  if (me.kind === 'denied' || mustChange(me.data)) {
    endVisit();
    status.set({ online: true, ended: true });
    if (!ended) { failures = 0; await deviceStore.deny().catch(() => undefined); }
    again();   // the same person may sign in again in another window
    return;
  }
  failures = 0;
  if (!isProfile(me.data)) { status.set({ online: false }); again(); return; }
  if (!await remember(me.data, asked)) { report(await identify()); return; }
  if (me.data.id !== user || wasOffline || restored || visitIsOver()) report({ kind: 'user', user: me.data, local: false });
  restored = false;
  if (me.data.id === user && (wasOffline || ended)) returned();
}

function again(): void {
  clearTimeout(timer);
  timer = setTimeout(() => void checkConnection(), PROBE_DELAYS[Math.min(failures, PROBE_DELAYS.length - 1)]!);
  failures += 1;
}

/** Follows the connection and the other windows. `onReturn` runs when waiting work may be sent again. */
export function watchSession(onIdentity: (identity: Identity) => void, onReturn: () => void): () => void {
  report = onIdentity;
  returned = onReturn;
  const look = () => {
    if (document.visibilityState === 'hidden') return;
    if (!status.get().online || status.get().ended || signOuts.pending()) void checkConnection();
  };
  const network = () => void checkConnection();
  const unwatch = deviceStore.watch(message => {
    if (message.topic === 'library' && current !== null) { restored = true; void checkConnection(); }
    if (message.topic !== 'session') return;
    // Another window signed out, or somebody else signed in there.
    void deviceStore.session().catch(() => null).then(async stored => {
      if (stored?.user && stored.user.id === current && message.left !== current) {
        if (message.again) { endVisit(); void checkConnection(); }   // what is under way here is from the sign-in before
        return;
      }
      const was = current;
      if (was !== null) onIdentity({ kind: 'sign_in', reason: null, waiting: false });
      const identity = await identify();
      onIdentity(identity);
      // Pages of this window may have noted their place while they closed. Only after a real sign-out:
      // when somebody else took over, the work of the first person has to stay.
      if (was !== null && message.left === was && currentUser() !== was) forgetLocally(was);
    });
  });
  window.addEventListener('online', network);
  window.addEventListener('offline', network);
  document.addEventListener('visibilitychange', look);
  return () => {
    report = () => undefined;
    returned = () => undefined;
    clearTimeout(timer);
    unwatch();
    window.removeEventListener('online', network);
    window.removeEventListener('offline', network);
    document.removeEventListener('visibilitychange', look);
  };
}
