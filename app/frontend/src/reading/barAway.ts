/** The reader's own top bar goes up out of sight while somebody reads down a pattern, and comes back on a small push
 * up, at the top of the pattern, and while the keyboard or its menu is in it: the way a phone browser treats its
 * address bar. It listens to whichever part of the reader scrolls (pages, text or a native pattern), so one rule covers
 * them all. The bar stays focusable while it is away, and focus brings it back. */
import { useEffect, useState, type RefObject } from 'react';

/** Where one scrolling part was, and where its direction last changed: the bar waits for a whole push, not a pixel. */
interface Seen { last: number; turn: number }

/** Decides from one scroll position whether the bar is away. Pure, for the tests. */
export function nextAway(seen: Seen, now: number, away: boolean, { off = 72, back = 32, top = 8 } = {}): { seen: Seen; away: boolean } {
  const down = now > seen.last;
  const turn = down !== (seen.last > seen.turn) ? seen.last : seen.turn;
  const next = { last: now, turn };
  if (now < top) return { seen: { last: now, turn: now }, away: false };
  if (down && now - turn >= off) return { seen: next, away: true };
  if (!down && turn - now >= back) return { seen: next, away: false };
  return { seen: next, away };
}

/** `root` holds the reader; its bar carries `data-read-bar`. `active` is false outside reading, and `reset` changes
 * with the pattern and its source, so a new one always starts with the bar in view. */
export function useBarAway(root: RefObject<HTMLElement>, active: boolean, reset: string): boolean {
  const [away, setAway] = useState(false);
  useEffect(() => {
    setAway(false);
    const node = root.current;
    if (!active || !node) return undefined;
    const seen = new WeakMap<EventTarget, Seen>();
    let now = false;
    const set = (value: boolean) => { if (value !== now) { now = value; setAway(value); } };
    const bar = () => node.querySelector<HTMLElement>('[data-read-bar]');
    const busy = () => { const own = bar(); return Boolean(own && (own.contains(document.activeElement) || own.querySelector('details[open]'))); };
    // Only the person's own reading moves the bar. Until they touch, scroll, or press a key, the scrolling is the page's
    // own (the remembered place being put back as the pages arrive), and the bar stays where it can be seen.
    let engaged = false;
    const engage = () => { engaged = true; };
    const onScroll = (event: Event) => {
      const target = event.target;
      if (!(target instanceof HTMLElement) || target.closest('[data-read-bar], [data-reading-notes]')) return;
      if (target.scrollHeight - target.clientHeight < 120) return;   // too little to read down for the bar to go
      const at = Math.max(0, target.scrollTop);
      if (!engaged) { seen.set(target, { last: at, turn: at }); return; }
      const step = nextAway(seen.get(target) ?? { last: at, turn: at }, at, now);
      seen.set(target, step.seen);
      set(busy() ? false : step.away);
    };
    const onFocus = (event: Event) => { if (bar()?.contains(event.target as Node)) set(false); };
    const onToggle = (event: Event) => { if ((event.target as HTMLDetailsElement).open && bar()?.contains(event.target as Node)) set(false); };
    node.addEventListener('scroll', onScroll, { capture: true, passive: true });   // scroll does not bubble; capture sees it
    node.addEventListener('focusin', onFocus);
    node.addEventListener('toggle', onToggle, true);
    const inputs = ['wheel', 'touchstart', 'pointerdown', 'keydown'] as const;
    for (const kind of inputs) node.addEventListener(kind, engage, { capture: true, passive: true });
    return () => {
      for (const kind of inputs) node.removeEventListener(kind, engage, { capture: true });
      node.removeEventListener('scroll', onScroll, { capture: true });
      node.removeEventListener('focusin', onFocus);
      node.removeEventListener('toggle', onToggle, true);
    };
  }, [root, active, reset]);
  return away;
}
