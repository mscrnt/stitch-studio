/** ST-165: endless loading on a page (endless.ts decides). `steps` are offered on every drawing; `fresh` names the
 * list being read (view, order and who is signed in), and a new name forgets everything about the old one. The end of
 * the list is watched a little before it comes into view.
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

export function useEndless(steps: Step[], fresh: string) {
  const [state, setState] = useState<EndlessState>('idle');
  const loader = useRef<Endless | null>(null);
  const [end, setEnd] = useState<HTMLElement | null>(null);
  useEffect(() => {
    const made = endless({ onState: setState });
    loader.current = made;
    return () => { made.stop(); if (loader.current === made) loader.current = null; };
  }, []);
  useEffect(() => { loader.current?.reset(); }, [fresh]);
  useEffect(() => { loader.current?.offer(steps); });
  useEffect(() => {
    if (!end || typeof IntersectionObserver === 'undefined') return undefined;
    const watch = new IntersectionObserver(entries => loader.current?.visible(entries.some(entry => entry.isIntersecting)), { rootMargin: '0px 0px 600px 0px' });
    watch.observe(end);
    let intent = -Infinity;
    const meant = () => { intent = performance.now(); };
    const key = (event: KeyboardEvent) => { if (SCROLLING.has(event.key)) meant(); };
    // A press on the page's own scroll bar lands on the root, outside any card or control.
    const bar = (event: PointerEvent) => { if (event.target === document.documentElement) meant(); };
    const read = () => { if (performance.now() - intent <= INTENT_MS) loader.current?.scrolled(); };
    const inputs: [string, EventListener][] = [['wheel', meant], ['touchmove', meant], ['keydown', key as EventListener], ['pointerdown', bar as EventListener]];
    for (const [name, listener] of inputs) document.addEventListener(name, listener, { passive: true, capture: true });
    document.addEventListener('scroll', read, { passive: true, capture: true });
    return () => {
      watch.disconnect();
      for (const [name, listener] of inputs) document.removeEventListener(name, listener, { capture: true });
      document.removeEventListener('scroll', read, { capture: true });
      loader.current?.visible(false);
    };
  }, [end]);
  const ask = useCallback(() => loader.current?.ask(), []);
  return { state, ask, end: setEnd };
}
