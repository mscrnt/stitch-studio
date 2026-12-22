import { useCallback, useEffect, useLayoutEffect, useRef, useState, type MutableRefObject, type RefObject } from 'react';
import { onVisitEnd } from '../offline/visit.ts';

export const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3, 4];
export const fit = (zoom: number) => Math.min(ZOOMS.at(-1)!, Math.max(ZOOMS[0]!, zoom));
/** The next step up or down from where the zoom is now, or nothing at the ends. */
export const stepZoom = (zoom: number, direction: 1 | -1) =>
  direction > 0 ? ZOOMS.find(value => value > zoom) : ZOOMS.findLast(value => value < zoom);

/**
 * Two fingers zoom the pattern, and so does a trackpad pinch (Ctrl and the wheel), around the point between them. The
 * zoom follows the fingers on the screen and is kept once, when they lift. A gesture that the browser cancels, one that
 * ends after another source came, a jump to another place and the end of a visit keep nothing: what was shown before
 * comes back, with its place.
 *
 * `box` takes the gestures (its touch-action leaves one finger to scrolling), `zoom` is the zoom that is saved now,
 * `source` names what the fingers are on, `moved` says whether the person moved the view themselves, `align` puts the
 * saved place back, and `keep` is called once with a zoom that is really different.
 */
export function useZoomGesture({ box, zoom, source, moved, align, keep }: {
  box: RefObject<HTMLElement | null>;
  zoom: number;
  source: string;
  moved: MutableRefObject<boolean>;
  align: () => void;
  keep: (zoom: number) => void;
}) {
  /** A zoom between fingers: shown, and kept only at the end. `x` and `y` are where they are, `cx` and `cy` that point at zoom 1. */
  const gesture = useRef<{ source: string; zoom: number; x: number; y: number; cx: number; cy: number; distance: number } | null>(null);
  /** The pause after a trackpad pinch, before it is kept. */
  const wheeling = useRef(0);
  const [live, setLive] = useState<number | null>(null);
  const liveNow = useRef<number | null>(null);

  // The fingers move the zoom on the screen; where they were stays under them.
  useLayoutEffect(() => {
    const now = gesture.current, element = box.current;
    if (live === null || !now || !element) return;
    element.scrollLeft = now.cx * live - now.x;
    element.scrollTop = now.cy * live - now.y;
  }, [live, box]);

  const zoomNow = useRef(zoom);
  zoomNow.current = zoom;
  const sourceNow = useRef(source);
  sourceNow.current = source;
  const alignNow = useRef(align);
  alignNow.current = align;
  const keepNow = useRef(keep);
  keepNow.current = keep;

  /** Ends a zoom without keeping it: what was shown before comes back, the zoom and the place, and nothing is saved. */
  const drop = useRef(() => {});
  drop.current = () => {
    clearTimeout(wheeling.current);
    if (!gesture.current) return;
    gesture.current = null;
    liveNow.current = null;
    moved.current = false;   // the scrolling that puts the place back is ours, and names no new place
    setLive(null);
  };
  const finish = useRef((_keep: boolean) => {});
  finish.current = keeping => {
    clearTimeout(wheeling.current);
    const now = gesture.current, final = liveNow.current;
    if (!now) return;
    // Only the source that the fingers were on: a zoom that ends after another source came keeps nothing.
    if (!keeping || now.source !== sourceNow.current) { drop.current(); requestAnimationFrame(() => alignNow.current()); return; }
    gesture.current = null;
    liveNow.current = null;
    const changed = final !== null && Math.abs(final - zoomNow.current) >= 0.01;
    if (changed) keepNow.current(Math.round(final! * 100) / 100);
    setLive(null);
    if (!changed) { moved.current = false; requestAnimationFrame(() => alignNow.current()); }   // as it was before the fingers came
  };

  useEffect(() => {
    const element = box.current;
    if (!element) return undefined;
    const begin = (x: number, y: number, distance: number) => {
      const rect = element.getBoundingClientRect(), from = liveNow.current ?? zoomNow.current;
      moved.current = true;
      gesture.current = { source: sourceNow.current, zoom: from, x: x - rect.left, y: y - rect.top, cx: (element.scrollLeft + x - rect.left) / from, cy: (element.scrollTop + y - rect.top) / from, distance };
    };
    const show = (next: number) => { liveNow.current = next; setLive(next); };
    const apart = (touches: TouchList) => Math.hypot(touches[0]!.clientX - touches[1]!.clientX, touches[0]!.clientY - touches[1]!.clientY) || 1;
    const touched = (event: TouchEvent) => {
      if (event.touches.length === 2 && !gesture.current) {
        begin((event.touches[0]!.clientX + event.touches[1]!.clientX) / 2, (event.touches[0]!.clientY + event.touches[1]!.clientY) / 2, apart(event.touches));
      } else if (event.touches.length > 2) finish.current(false);
    };
    const moving = (event: TouchEvent) => {
      const now = gesture.current;
      if (!now || event.touches.length !== 2) return;
      if (event.cancelable) event.preventDefault();   // the two fingers zoom the pattern, and do not scroll it
      show(fit(now.zoom * apart(event.touches) / now.distance));
    };
    const lifted = (event: TouchEvent) => { if (event.touches.length < 2) finish.current(true); };
    const cancelled = () => finish.current(false);
    const wheel = (event: WheelEvent) => {
      if (!event.ctrlKey) return;   // an ordinary wheel scrolls
      event.preventDefault();
      if (!gesture.current) begin(event.clientX, event.clientY, 1);
      gesture.current!.distance *= Math.exp(-event.deltaY / 300);
      show(fit(gesture.current!.zoom * gesture.current!.distance));
      clearTimeout(wheeling.current);
      wheeling.current = window.setTimeout(() => finish.current(true), 300);
    };
    element.addEventListener('touchstart', touched, { passive: true });
    element.addEventListener('touchmove', moving, { passive: false });
    element.addEventListener('touchend', lifted);
    element.addEventListener('touchcancel', cancelled);
    element.addEventListener('wheel', wheel, { passive: false });
    const ended = onVisitEnd(() => drop.current());   // signed out, or another library: nothing of it is kept
    return () => {
      ended();
      drop.current();
      element.removeEventListener('touchstart', touched);
      element.removeEventListener('touchmove', moving);
      element.removeEventListener('touchend', lifted);
      element.removeEventListener('touchcancel', cancelled);
      element.removeEventListener('wheel', wheel);
    };
  }, [box, moved]);

  return {
    /** The zoom on the screen now: between fingers while they move, the saved one otherwise. */
    shown: live ?? zoom,
    live,
    /** Whether fingers are on the pattern now: their zoom is not a place to save. */
    busy: useCallback(() => gesture.current !== null, []),
    /** Ends a zoom and keeps nothing. Stable, for a jump or another source. */
    drop: useCallback(() => drop.current(), []),
  };
}
