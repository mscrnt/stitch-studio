/** ST-165: endless loading on a page (endless.ts decides). `steps` are offered on every drawing; `fresh` names the
 * list being read (view, order and who is signed in), and a new name forgets everything about the old one. The end of
 * the list counts as reached `AHEAD` screens before it comes into view, so that the next page is usually there before
 * the reader is (ST-174). Where the end stands is measured on the screen, whichever box scrolls: on a wide screen the
 * app shell scrolls, and the browser's intersection watcher would see nothing below the shell's edge.
 *
 * Only the reader's own scrolling counts as reading on: a scroll soon after a wheel, a touch, a scrolling key or a press
 * on the page's scroll bar, the way the reader tells its own scrolling from a restored place (pages/RecipeViewer.jsx).
 * The page growing, the browser keeping its place as cards arrive, or a place restored by the app is not reading on,
 * so it never lets more pages load by themselves. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { endless, type Endless, type EndlessState, type Step } from './endless.ts';

/** Keys that scroll a page when nothing else takes them. */
const SCROLLING = new Set(['ArrowDown', 'ArrowUp', 'PageDown', 'PageUp', 'End', 'Home', ' ', 'Spacebar']);
/** How long after the reader's input a scroll is still theirs: a fling goes on for a while. */
export const INTENT_MS = 1200;
/** How many screen heights below the screen the end of the list counts as reached. */
export const AHEAD = 2.5;

/** Whether the end of the list is shown, and within `AHEAD` screens below the screen. */
function near(end: HTMLElement): boolean {
  if (!end.isConnected || end.getClientRects().length === 0) return false;
  const { top, bottom } = end.getBoundingClientRect();
  const height = window.innerHeight || document.documentElement.clientHeight;
  return bottom >= 0 && top <= height * (1 + AHEAD);
}

export function useEndless(steps: Step[], fresh: string) {
  const [state, setState] = useState<EndlessState>('idle');
  const loader = useRef<Endless | null>(null);
  const [end, setEnd] = useState<HTMLElement | null>(null);
  const look = useRef<(() => void) | null>(null);
  useEffect(() => {
    const made = endless({ onState: setState });
    loader.current = made;
    return () => { made.stop(); if (loader.current === made) loader.current = null; };
  }, []);
  useEffect(() => { loader.current?.reset(); }, [fresh]);
  // What would load more, while the end still counts as where it was before this drawing: a page that came while the end
  // was in reach leads on to the next one (endless.ts). Then where the end stands now that the page is drawn.
  useEffect(() => { loader.current?.offer(steps); look.current?.(); });
  useEffect(() => {
    if (!end) return undefined;
    let seen: boolean | null = null;
    const check = () => { const now = near(end); if (now !== seen) { seen = now; loader.current?.visible(now); } };
    look.current = check;
    // Also when something other than scrolling moves the end, such as the page or the window changing size.
    const watch = typeof IntersectionObserver === 'undefined' ? null : new IntersectionObserver(check, { rootMargin: `0px 0px ${AHEAD * 100}% 0px` });
    watch?.observe(end);
    window.addEventListener('resize', check, { passive: true });
    check();
    let intent = -Infinity;
    const meant = () => { intent = performance.now(); };
    const key = (event: KeyboardEvent) => { if (SCROLLING.has(event.key)) meant(); };
    // A press on the page's own scroll bar lands on the root, outside any card or control.
    const bar = (event: PointerEvent) => { if (event.target === document.documentElement) meant(); };
    const read = () => { check(); if (performance.now() - intent <= INTENT_MS) loader.current?.scrolled(); };
    const inputs: [string, EventListener][] = [['wheel', meant], ['touchmove', meant], ['keydown', key as EventListener], ['pointerdown', bar as EventListener]];
    for (const [name, listener] of inputs) document.addEventListener(name, listener, { passive: true, capture: true });
    document.addEventListener('scroll', read, { passive: true, capture: true });
    return () => {
      watch?.disconnect();
      window.removeEventListener('resize', check);
      if (look.current === check) look.current = null;
      for (const [name, listener] of inputs) document.removeEventListener(name, listener, { capture: true });
      document.removeEventListener('scroll', read, { capture: true });
      loader.current?.visible(false);
    };
  }, [end]);
  const ask = useCallback(() => loader.current?.ask(), []);
  return { state, ask, end: setEnd };
}
