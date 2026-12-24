/** A row of controls that gets out of the way while somebody reads down a page, and comes back on a small push up:
 * the way a phone feed behaves.
 *
 * The row keeps a seat of its own size in the page, so nothing moves when it goes. While the seat is still on the
 * screen the row sits in it; once the page has been read past it, the row is held at the top of the screen and may
 * slide out of sight. `position: sticky` cannot do this here, because the app shell and the page around it clip
 * sideways and so count as scrolling boxes that never scroll.
 *
 * The row is always shown at the top of a page, while anything inside it has the keyboard, and while a menu or a
 * select inside it is open, so nobody loses a control they are using. */
import { useEffect, useRef, useState } from 'react';

/** The element that really scrolls behind this one. On a phone the page itself scrolls, but a panel may scroll on its
 * own, and then that is what the row has to listen to. */
function scrollerOf(node: HTMLElement | null): HTMLElement | Window {
  for (let item = node?.parentElement ?? null; item; item = item.parentElement) {
    const style = window.getComputedStyle(item);
    if (/(auto|scroll)/.test(style.overflowY) && item.scrollHeight > item.clientHeight + 1) return item;
  }
  return window;
}
const topOf = (target: HTMLElement | Window) => (target === window ? window.scrollY : (target as HTMLElement).scrollTop);

export interface HideOnScroll<T extends HTMLElement> {
  /** Goes on the element that keeps the row's place in the page. */
  slot: React.RefObject<HTMLDivElement>;
  /** Goes on the row itself. */
  ref: React.RefObject<T>;
  /** True while the row is out of view. */
  hidden: boolean;
}

/** `away`: how far down somebody scrolls before the row goes. `back`: the small push up that brings it back. */
export function useHideOnScroll<T extends HTMLElement = HTMLDivElement>({ away = 72, back = 32 } = {}): HideOnScroll<T> {
  const slot = useRef<HTMLDivElement>(null);
  const ref = useRef<T>(null);
  const [hidden, setHidden] = useState(false);
  useEffect(() => {
    const seat = slot.current;
    const node = ref.current;
    if (!seat || !node) return undefined;
    // ST-173: which box scrolls can change after this mounts (a window made narrower, a phone or tablet turned: the app
    // shell scrolls on a wide screen, the page itself on a phone), so it is found again each time and every scroll counts.
    let target = scrollerOf(seat);
    let last = topOf(target);
    let turn = last;             // where the direction last changed: the row waits for a whole push, not every pixel
    let frame = 0;
    // A control in use keeps the row: the keyboard is in it, or a menu or a select of its own is open.
    const busy = () => node.contains(document.activeElement) || Boolean(node.querySelector('[aria-expanded="true"]'));
    /** The row in its seat, or held at the top of the screen over the same width. Returns whether it is held. */
    const place = () => {
      const box = seat.getBoundingClientRect();
      const tall = `${node.offsetHeight}px`;
      if (seat.style.height !== tall) seat.style.height = tall;
      const held = box.top <= 0 && box.width > 0;
      node.style.position = held ? 'fixed' : 'absolute';
      node.style.left = held ? `${Math.round(box.left)}px` : '0px';
      node.style.width = held ? `${Math.round(box.width)}px` : '100%';
      return held;
    };
    const read = () => {
      frame = 0;
      const scroller = scrollerOf(seat);
      if (scroller !== target) { target = scroller; last = turn = Math.max(0, topOf(target)); }
      const now = Math.max(0, topOf(target));
      const down = now > last;
      if (down !== (last > turn)) turn = last;
      last = now;
      if (!place() || busy()) { setHidden(false); turn = now; return; }
      if (down && now - turn >= away) setHidden(true);
      else if (!down && turn - now >= back) setHidden(false);
    };
    const onScroll = () => { if (!frame) frame = window.requestAnimationFrame(read); };
    const onFocus = () => { if (busy()) setHidden(false); };
    document.addEventListener('scroll', onScroll, { passive: true, capture: true });   // the window's and any box's
    window.addEventListener('resize', onScroll, { passive: true });
    node.addEventListener('focusin', onFocus);
    node.addEventListener('click', onFocus);
    const watch = new ResizeObserver(onScroll);
    watch.observe(node);
    watch.observe(seat);
    read();
    return () => {
      if (frame) window.cancelAnimationFrame(frame);
      watch.disconnect();
      document.removeEventListener('scroll', onScroll, { capture: true });
      window.removeEventListener('resize', onScroll);
      node.removeEventListener('focusin', onFocus);
      node.removeEventListener('click', onFocus);
    };
  }, [away, back]);
  return { slot, ref, hidden };
}
