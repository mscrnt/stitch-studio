import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type MutableRefObject, type ReactNode } from 'react';
import { Maximize2, Minimize2, ZoomIn, ZoomOut } from 'lucide-react';
import { useReadingControls, useFullscreen } from './Immersive.tsx';
import { useContentTap } from './tap.ts';
import { stepZoom, useZoomGesture, ZOOMS } from './zoom.ts';
import { fill, type Translate } from '../projects/text.ts';
import './reading.css';

export type ReaderPage = { key: string; src: string; alt: string };
/** A place in a document: the page at the top of the screen and how far into it the reading goes. */
export type ReadingAt = { page: number; offset: number };
export type ReaderApi = { enter: () => void; leave: (refocus?: boolean) => void };

/**
 * A pattern to read: its pages and nothing else. Two fingers zoom it, one finger moves it, the buttons zoom it too, and
 * a tap on a page gives it the whole screen, where the buttons lie over the pattern and go away by themselves.
 *
 * The library reader and the reader of a project share the gestures (zoom.ts, tap.ts) and the buttons over a full
 * screen (Immersive.tsx); this is the library's own surface for pages.
 */
export default function ReaderSurface({ source, pages, zoom, onZoom, at, onAt, label, t, bar, api, onImmersive, children }: {
  /** What is shown: another document or another source of the same one starts over. */
  source: string;
  pages: ReaderPage[];
  zoom: number;
  onZoom: (zoom: number, at: ReadingAt | null) => void;
  /** Where the reading was: applied while the pages load, until the person moves. */
  at: ReadingAt;
  onAt: (at: ReadingAt, scrollTop: number) => void;
  label: string;
  t: Translate;
  /** The actions of the page this reader is on, for the bar over a full screen. */
  bar?: ReactNode;
  api?: MutableRefObject<ReaderApi | null>;
  /** Said when the pattern takes the whole screen, or gives it back: the page around it steps aside. */
  onImmersive?: (on: boolean) => void;
  /** Shown in place of the pages while there are none. */
  children?: ReactNode;
}) {
  const root = useRef<HTMLElement>(null);
  const barBox = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const moved = useRef(false);
  const anchor = useRef(at);
  const [page, setPage] = useState(at.page);
  const { focus, enter, leave } = useFullscreen(root);
  const immersive = Boolean(focus);
  const controls = useReadingControls(immersive, barBox);

  const parts = () => Array.from(list.current?.children ?? []) as HTMLElement[];
  const partsNow = useRef(parts);
  partsNow.current = parts;

  const align = useCallback(() => {
    const target = partsNow.current().at(anchor.current.page);
    if (!box.current || !target || moved.current) return;
    box.current.scrollTop = target.offsetTop + anchor.current.offset * target.offsetHeight;
  }, []);

  /** The page at the top of the box now, and how far into it, or nothing where there is none to name. */
  const here = (): ReadingAt | null => {
    if (!box.current) return null;
    const top = box.current.scrollTop;
    const blocks = partsNow.current();
    if (!blocks.length) return null;
    const index = Math.max(0, blocks.findLastIndex(item => item.offsetTop <= top + 1));
    const current = blocks[index]!;
    return { page: index, offset: Math.round(Math.min(1, Math.max(0, (top - current.offsetTop) / Math.max(1, current.offsetHeight))) * 1000) / 1000 };
  };

  const { shown, busy, drop } = useZoomGesture({
    box, zoom, source, moved, align,
    keep: next => onZoom(next, here()),
  });

  // Another document or another source starts over: a zoom still going on belongs to what was shown before, and keeps
  // nothing. The place of the new source is applied once here; the saves that follow must not scroll the reading back.
  const start = useRef(at);
  start.current = at;
  useLayoutEffect(() => {
    drop();
    anchor.current = start.current;
    moved.current = false;
    setPage(start.current.page);
    align();
  }, [source, drop, align]);

  // Pages arrive one after another and move the ones below them: the place is applied again until the person moves.
  useEffect(() => {
    const observer = new ResizeObserver(() => align());
    if (list.current) observer.observe(list.current);
    if (box.current) observer.observe(box.current);
    return () => observer.disconnect();
  }, [align, source]);

  const scrolled = () => {
    if (!moved.current || busy()) return;   // our own alignment, or a zoom that is still going on
    const now = here();
    if (!now || !box.current) return;
    if (now.page === anchor.current.page && Math.abs(now.offset - anchor.current.offset) < 0.004) return;
    anchor.current = now;
    setPage(now.page);
    onAt(now, box.current.scrollTop);
  };
  const reader = () => { moved.current = true; };

  useContentTap(box, () => { if (immersive) controls.toggle(); else void enter(); });

  useEffect(() => {
    if (api) api.current = { enter: () => void enter(), leave };
    return () => { if (api) api.current = null; };
  }, [api, enter, leave]);

  const told = useRef(onImmersive);
  told.current = onImmersive;
  useEffect(() => { told.current?.(immersive); }, [immersive]);
  // Taken away while it fills the screen (another source, another pattern): the page around it gets its place back.
  useEffect(() => () => { told.current?.(false); }, []);

  useEffect(() => {
    if (!immersive) return undefined;
    const pressed = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented) { event.preventDefault(); leave(); }
    };
    window.addEventListener('keydown', pressed);
    return () => window.removeEventListener('keydown', pressed);
  }, [immersive, leave]);

  const step = (direction: 1 | -1) => {
    const next = stepZoom(zoom, direction);
    if (next) onZoom(next, here());
  };

  return (
    <section ref={root} className={`reader${immersive ? ' reader--immersive' : ''}`} aria-label={label} data-reading-surface data-focus={focus || undefined}>
      <div ref={barBox} className="reading-bar" data-immersive={immersive ? '' : undefined} {...controls.barProps}>
        <span className="reading-count" data-reading-count aria-label={pages.length > 0 ? `${fill(t('projectPage'), { n: page + 1 })} / ${pages.length}` : undefined}>
          {pages.length > 0 && <>
            <span className="reading-count-long">{fill(t('projectPage'), { n: page + 1 })}</span>
            <span className="reading-count-short" aria-hidden="true">{page + 1}</span>
            {` / ${pages.length}`}
          </>}
        </span>
        <button type="button" className="reading-icon-button" data-reading-zoom="out" onClick={() => step(-1)} disabled={zoom <= ZOOMS[0]!} aria-label={t('projectZoomOut')}><ZoomOut size={18} /></button>
        <span className="reading-zoom" data-zoom={shown}>{Math.round(shown * 100)}%</span>
        <button type="button" className="reading-icon-button" data-reading-zoom="in" onClick={() => step(1)} disabled={zoom >= ZOOMS.at(-1)!} aria-label={t('projectZoomIn')}><ZoomIn size={18} /></button>
        {bar}
        {immersive
          ? <button type="button" className="reading-button" data-reading-exit onClick={leave} aria-label={t('exitFullscreen')}><Minimize2 size={17} /><span>{t('readExit')}</span></button>
          : <button type="button" className="reading-icon-button" data-reading-enter onClick={() => void enter()} aria-label={t('openFull')} title={t('openFull')}><Maximize2 size={18} /></button>}
      </div>
      <div ref={box} className="reading-scroll" data-reading-scroll tabIndex={0} onScroll={scrolled}
        onWheel={reader} onTouchStart={reader} onPointerDown={reader} onKeyDown={reader}>
        <div ref={list} key={source} className="reading-list" style={{ width: `calc(min(100%, 900px) * ${shown})` } as CSSProperties}>
          {pages.map(item => (
            <div key={item.key} className="reading-page" data-reading-page>
              <img src={item.src} alt={item.alt} draggable={false} />
            </div>
          ))}
        </div>
        {pages.length === 0 && children}
      </div>
    </section>
  );
}
