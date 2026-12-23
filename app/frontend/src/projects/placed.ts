/** ST-164: where the app opens. Signing in opens the person's start page (My Library unless they chose another). A
 * reload, or the browser bringing the tab back (back/forward, a restored session), returns to where they were, as it
 * always did: the start page is not a reason to lose one's place in a project. Nothing about the place itself is kept
 * here.
 * R2: the mark in sessionStorage alone does not prove that. A window opened from the app (window.open, a link with an
 * opener) starts with a copy of its opener's sessionStorage, mark included. So the mark counts only when this page was
 * itself reloaded or brought back, as the browser's own navigation entry says; any other opening of the page, and a
 * browser that does not say, starts from the start page. */
const PREFIX = 'stitch_placed_';

type Store = Pick<Storage, 'getItem' | 'setItem' | 'removeItem' | 'key' | 'length'>;
const tab = (): Store | null => { try { return globalThis.sessionStorage ?? null; } catch { return null; } };

/** How this page was opened, as the browser's navigation entry says: 'navigate', 'reload', 'back_forward', or null. */
export function openedAs(): string | null {
  try {
    const [entry] = globalThis.performance?.getEntriesByType?.('navigation') ?? [];
    return typeof (entry as PerformanceNavigationTiming | undefined)?.type === 'string' ? (entry as PerformanceNavigationTiming).type : null;
  } catch { return null; }
}
const RETURNS = new Set(['reload', 'back_forward']);

/** Whether this page is the same tab coming back after it already placed this person once since they signed in. */
export function placedInTab(user: string | null | undefined, store: Store | null = tab(), opened: string | null = openedAs()): boolean {
  if (!user || !store || !RETURNS.has(opened ?? '')) return false;
  try { return store.getItem(PREFIX + user) === '1'; } catch { return false; }
}

export function markPlacedInTab(user: string | null | undefined, store: Store | null = tab()): void {
  if (!user || !store) return;
  try { store.setItem(PREFIX + user, '1'); } catch { /* a private window may refuse: the start page decides then */ }
}

/** Signing in: the start page decides again, for whoever signs in. */
export function forgetPlacedInTab(store: Store | null = tab()): void {
  if (!store) return;
  try {
    const keys: string[] = [];
    for (let at = 0; at < store.length; at += 1) { const key = store.key(at); if (key?.startsWith(PREFIX)) keys.push(key); }
    for (const key of keys) store.removeItem(key);
  } catch { /* nothing kept, nothing to forget */ }
}
