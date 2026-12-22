import { useEffect, useRef, type RefObject } from 'react';

/** How far a finger may travel and still be a tap, and how long a tap may last. */
const SLIP = 10;
const HELD = 600;
/** A second tap within this comes as a double tap, which belongs to the document, not to us. */
const AGAIN = 280;

const KEEPS_ITS_OWN = 'a, button, input, textarea, select, summary, label, details, [role="button"], [role="link"], [contenteditable="true"], [data-no-immersive]';

/**
 * A tap on the document itself, told apart from everything else that happens on it: a drag, two fingers, a long press, a
 * double tap, a tap on a link or a button, and a tap that ends a selection all keep what they do and are not taps here.
 * Nothing is ever prevented, so the pattern keeps its own scrolling, zooming and selecting.
 *
 * The one implementation for both readers: the library pattern and the pattern of a project.
 */
export function useContentTap(element: RefObject<HTMLElement | null>, tapped: () => void, enabled = true) {
  const act = useRef(tapped);
  act.current = tapped;
  useEffect(() => {
    const box = element.current;
    if (!box || !enabled) return undefined;
    let now: { id: number; x: number; y: number; at: number; target: Element | null } | null = null;
    let fingers = 0;
    let waiting = 0;
    const stop = () => { window.clearTimeout(waiting); waiting = 0; };
    const down = (event: PointerEvent) => {
      fingers += 1;
      stop();   // a second tap belongs to the document: the first one does nothing
      now = fingers > 1 ? null : { id: event.pointerId, x: event.clientX, y: event.clientY, at: Date.now(), target: event.target instanceof Element ? event.target : null };
    };
    const move = (event: PointerEvent) => {
      if (now && event.pointerId === now.id && Math.hypot(event.clientX - now.x, event.clientY - now.y) > SLIP) now = null;
    };
    const up = (event: PointerEvent) => {
      fingers = Math.max(0, fingers - 1);
      const tap = now;
      now = null;
      if (!tap || event.pointerId !== tap.id || fingers > 0) return;
      if (Date.now() - tap.at > HELD) return;
      if (Math.hypot(event.clientX - tap.x, event.clientY - tap.y) > SLIP) return;
      if (tap.target?.closest(KEEPS_ITS_OWN)) return;
      const chosen = window.getSelection?.();
      if (chosen && !chosen.isCollapsed) return;   // the tap ends a selection
      stop();
      waiting = window.setTimeout(() => { waiting = 0; act.current(); }, AGAIN);
    };
    const away = () => { now = null; fingers = 0; stop(); };
    box.addEventListener('pointerdown', down, { passive: true });
    box.addEventListener('pointermove', move, { passive: true });
    box.addEventListener('pointerup', up, { passive: true });
    box.addEventListener('pointercancel', away, { passive: true });
    return () => {
      stop();
      box.removeEventListener('pointerdown', down);
      box.removeEventListener('pointermove', move);
      box.removeEventListener('pointerup', up);
      box.removeEventListener('pointercancel', away);
    };
  }, [element, enabled]);
}
