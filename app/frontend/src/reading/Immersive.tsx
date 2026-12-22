import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type RefObject } from 'react';
import { Eye, EyeOff } from 'lucide-react';
import { browserStorage } from '../utils/preview.mjs';
import type { Translate } from '../projects/text.ts';

/** How long the buttons stay after they were shown, when nobody is using them. */
const IDLE = 3000;
const KEY = 'stitch_reading_controls_v1';

const listeners = new Set<() => void>();
let choice: boolean | null = null;

function read(): boolean {
  if (choice === null) {
    try { choice = browserStorage().getItem(KEY) === 'keep'; } catch { choice = false; }
  }
  return choice;
}

/** "Keep buttons visible": one choice for this device, for every pattern and project it reads. */
export function keepControls(keep: boolean) {
  choice = keep;
  try { if (keep) browserStorage().setItem(KEY, 'keep'); else browserStorage().removeItem(KEY); } catch { /* this visit only */ }
  listeners.forEach(tell => tell());
}

export function useKeepControls() {
  return useSyncExternalStore(
    useCallback((tell: () => void) => { listeners.add(tell); return () => { listeners.delete(tell); }; }, []),
    read,
    () => false,
  );
}

/** The choice itself, for a reading menu. */
export function KeepControls({ t, className = 'project-button' }: { t: Translate; className?: string }) {
  const keep = useKeepControls();
  return (
    <button type="button" className={className} data-keep-controls={keep ? 'on' : 'off'} aria-pressed={keep}
      onClick={() => keepControls(!keep)}>
      {keep ? <Eye size={18} /> : <EyeOff size={18} />}<span>{t('readKeepControls')}</span>
    </button>
  );
}

/**
 * A pattern that fills the screen: the browser's own full screen where it is allowed, and the page itself covering the
 * window where it is not, or where it is refused. Leaving it brings the keyboard back to the button that opened it;
 * neither way touches the place or the zoom, which belong to the reader underneath.
 */
export function useFullscreen(root: RefObject<HTMLElement | null>) {
  const [focus, setFocus] = useState<'' | 'full' | 'view'>('');
  const opener = useRef<HTMLElement | null>(null);
  // `refocus: false` is for leaving on the way to something else (notes, a dialog): that place takes the keyboard.
  const leave = useCallback((refocus: unknown = true) => {
    setFocus('');
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
    const back = opener.current;
    opener.current = null;
    if (refocus !== false) requestAnimationFrame(() => back?.isConnected && back.focus({ preventScroll: true }));
  }, []);
  const enter = useCallback(async () => {
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const box = root.current;
    if (box && document.fullscreenEnabled) {
      try { await box.requestFullscreen({ navigationUI: 'hide' }); setFocus('full'); return; } catch { /* refused: the page itself, without the browser's help */ }
    }
    setFocus('view');
  }, [root]);
  useEffect(() => {
    if (focus !== 'full') return undefined;
    // Leaving full screen in the browser's own way leaves the focus view too.
    const changed = () => { if (!document.fullscreenElement) leave(); };
    document.addEventListener('fullscreenchange', changed);
    return () => document.removeEventListener('fullscreenchange', changed);
  }, [focus, leave]);
  useEffect(() => () => { if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined); }, []);
  return { focus, enter, leave };
}

/**
 * The buttons over a pattern that fills the screen: there when it opens, away after a short while, back with one tap,
 * and staying while a menu is open, while a button has the keyboard's attention, or when the person asked for them to
 * stay. While they are away they take no taps at all (pointer-events in reading.css), so the pattern keeps every
 * gesture; the keyboard still reaches them, and reaching them brings them back.
 */
export function useReadingControls(immersive: boolean, bar?: RefObject<HTMLElement | null>) {
  const keep = useKeepControls();
  const [shown, setShown] = useState(true);
  const [held, setHeld] = useState(false);
  const holding = useRef(false);
  holding.current = held;
  const timer = useRef(0);

  const later = useCallback(() => {
    window.clearTimeout(timer.current);
    if (!immersive || keep || holding.current) return;
    timer.current = window.setTimeout(() => setShown(false), IDLE);
  }, [immersive, keep]);

  const reveal = useCallback(() => { setShown(true); later(); }, [later]);
  const toggle = useCallback(() => {
    setShown(now => {
      if (now && !keep && !holding.current) { window.clearTimeout(timer.current); return false; }
      return true;
    });
    later();
  }, [keep, later]);
  /** A menu that is open, or a control in use, keeps the buttons where they are. */
  const hold = useCallback((on: boolean) => setHeld(on), []);

  // A menu of the bar itself holds them open for as long as it is open. The event does not bubble, so it is caught.
  useEffect(() => {
    const element = bar?.current;
    if (!element) return undefined;
    const look = () => setHeld(element.querySelector('details[open]') !== null);
    element.addEventListener('toggle', look, true);
    return () => element.removeEventListener('toggle', look, true);
  }, [bar, immersive]);
  useEffect(() => { if (held) window.clearTimeout(timer.current); else later(); }, [held, later]);

  // Shown whenever the pattern fills the screen, and again whenever the choice changes.
  useEffect(() => { setShown(true); later(); return () => window.clearTimeout(timer.current); }, [immersive, keep, later]);

  const visible = shown || held || keep || !immersive;
  return {
    shown: visible,
    keep,
    reveal,
    toggle,
    hold,
    /** For the bar itself: the keyboard and any use of a button bring it back. */
    barProps: {
      'data-reading-controls': visible ? 'shown' : 'hidden',
      onFocusCapture: reveal,
      onPointerDownCapture: reveal,
      onKeyDownCapture: reveal,
    },
  };
}
