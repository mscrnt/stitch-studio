import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import { ZoomIn, ZoomOut } from 'lucide-react';
import { usePinnedFile, usePinnedText } from '../offline/keep.ts';
import { onVisitEnd } from '../offline/visit.ts';
import { useStatus } from '../offline/Offline.tsx';
import PatternText from '../library/PatternText.tsx';
import { plainWords } from './anchors.ts';
import type { DraftSync } from './sync.ts';
import { fill, type Translate } from './text.ts';
import type { PinnedFile, PinnedSource, ReadingPlace } from './types.ts';

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3, 4];
const fit = (zoom: number) => Math.min(ZOOMS.at(-1)!, Math.max(ZOOMS[0]!, zoom));

function PinnedPage({ projectId, file, number, t }: { projectId: string; file: PinnedFile; number: number; t: Translate }) {
  const [broken, setBroken] = useState(!file.available);
  const { online } = useStatus();
  const source = usePinnedFile(projectId, file.id);
  // Without a connection the file may be perfectly fine on the server.
  useEffect(() => { if (online) setBroken(!file.available); }, [online, file.available]);
  return (
    <div className="pattern-page" data-page={number}>
      {broken ? <p className="project-error" role="alert">{fill(t('projectPage'), { n: number })}: {t(online ? 'projectFileMissing' : 'needsConnection')}</p>
        : source && <img src={source} alt={fill(t('projectPage'), { n: number })} onError={() => setBroken(true)} />}
    </div>
  );
}

function PinnedText({ projectId, file, source, t }: { projectId: string; file: PinnedFile; source: PinnedSource; t: Translate }) {
  const { online } = useStatus();
  const { text, failed } = usePinnedText(projectId, file, online);
  if (failed) return <p className="project-error" role="alert">{t(online ? 'projectFileMissing' : 'needsConnection')}</p>;
  return text === null ? <p role="status">{t('loading')}</p> : <PatternText content={text} format={source.format ?? 'plain'} prefix="pinned" />;
}

/**
 * The parts of a pinned text as the reader shows them, in words for comparing (anchors.ts), so that a place in the text
 * is said to be here only when it really is. Drawn once, out of sight, with the reader's own component: the same parts
 * as on the screen, for plain text and Markdown alike. `undefined` while the text is read, `null` when it cannot be.
 */
export function TextParts({ projectId, source, onParts }: { projectId: string; source: PinnedSource; onParts: (parts: string[] | null | undefined) => void }) {
  const { online } = useStatus();
  const { text, failed } = usePinnedText(projectId, source.original!, online);
  const box = useRef<HTMLDivElement>(null);
  const [read, setRead] = useState<string | null>(null);
  const report = useRef(onParts);
  report.current = onParts;
  useLayoutEffect(() => {
    if (text === null) { report.current(failed ? null : undefined); return; }
    if (read === text) return;
    const shown = box.current?.querySelector('.recipe-markdown')?.children;
    report.current(Array.from(shown ?? [], part => plainWords(part.textContent ?? '')));
    setRead(text);
  }, [text, failed, read]);
  return text !== null && read !== text
    ? <div hidden ref={box}><PatternText content={text} format={source.format ?? 'plain'} prefix="pinned-parts" /></div> : null;
}

/**
 * The pinned pages, kept at the reader's place.
 *
 * The place is a page plus a fraction of its height, so it means the same on
 * every screen and zoom. Until the reader moves, the place is applied again
 * whenever a page finishes loading and shifts the ones below it. The "pages"
 * of a text are its paragraphs, headings, lists and tables.
 *
 * Two fingers zoom here, and so does a trackpad pinch (Ctrl and the wheel), around the point between them. Only this box
 * takes them (touch-action in projects.css): one finger scrolls as always, and the browser zooms everywhere else. The
 * zoom is kept once, when the fingers lift; a gesture that the browser cancels changes nothing.
 */
export default function PatternPages({ projectId, sources, place, jump, mark = null, actions = null, t }: {
  projectId: string; sources: PinnedSource[]; place: DraftSync<ReadingPlace>; jump: number; t: Translate;
  /** The place of the chosen working step: outlined, and the pattern itself stays as it is. */
  mark?: { source: string; page: number } | null;
  /** Reading controls of the workbench, at the end of the bar. */
  actions?: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const moved = useRef(false);
  const saved = place.view().value!;
  const source = sources.find(item => item.source === saved.source) ?? sources[0]!;
  const isText = source.source === 'text';
  /** Nothing while a text is still loading. */
  const parts = () => list.current ? Array.from((isText ? list.current.querySelector('.recipe-markdown')?.children : list.current.children) ?? []) as HTMLElement[] : [];
  const partsNow = useRef(parts);
  partsNow.current = parts;
  const zoom = saved.zoom;
  const anchor = useRef({ page: saved.page, offset: saved.page_offset, top: saved.scroll_y });
  const [page, setPage] = useState(saved.page);
  /** A zoom between fingers: shown, and kept only at the end. `x` and `y` are where they are, `cx` and `cy` that point at zoom 1. */
  const gesture = useRef<{ source: string; zoom: number; x: number; y: number; cx: number; cy: number; distance: number } | null>(null);
  /** The pause after a trackpad pinch, before it is kept. */
  const wheeling = useRef(0);
  const [live, setLive] = useState<number | null>(null);
  const liveNow = useRef<number | null>(null);
  const shown = live ?? zoom;

  const align = useCallback(() => {
    const target = partsNow.current().at(anchor.current.page);
    if (!box.current || !target || gesture.current) return;
    const { page: index, offset, top } = anchor.current;
    box.current.scrollTop = index === 0 && offset === 0 ? top : target.offsetTop + offset * target.offsetHeight;
  }, []);

  // A zoom still going on belongs to what was shown before a jump or another source: it ends here and keeps nothing.
  useLayoutEffect(() => { drop.current(); }, [jump, source.source]);
  useLayoutEffect(() => {
    const value = place.view().value!;
    anchor.current = { page: value.page, offset: value.page_offset, top: value.scroll_y };
    moved.current = false;
    setPage(value.page);
    align();
  }, [jump, source, place, align]);

  useEffect(() => {
    const observer = new ResizeObserver(() => { align(); setLoaded(count => count + 1); });
    observer.observe(list.current!);
    observer.observe(box.current!);
    return () => observer.disconnect();
  }, [align, source.source]);

  // Looked for again when a text finishes loading, which changes the size of the list.
  const [loaded, setLoaded] = useState(0);
  useEffect(() => {
    const target = mark && mark.source === source.source ? partsNow.current().at(mark.page) : undefined;
    target?.classList.add('pattern-part--marked');
    target?.setAttribute('data-step-mark', '');
    return () => { target?.classList.remove('pattern-part--marked'); target?.removeAttribute('data-step-mark'); };
  }, [mark?.source, mark?.page, source.source, loaded]);

  const remember = (change: Partial<ReadingPlace>) => place.edit({ ...place.view().value!, source: source.source, ...change });

  /** The page and the part of it at the top of the box now, or null where there is none to name. */
  const here = () => {
    if (!box.current || !list.current) return null;
    const top = box.current.scrollTop;
    const pages = parts();
    if (!pages.length) return null;
    const index = Math.max(0, pages.findLastIndex(item => item.offsetTop <= top + 1));
    const current = pages[index]!;
    if (index > 9999) return null;   // beyond what a place can name
    return { index, offset: Math.round(Math.min(1, Math.max(0, (top - current.offsetTop) / current.offsetHeight)) * 1000) / 1000 };
  };
  const scrolled = () => {
    if (!moved.current || gesture.current) return;   // our own alignment, or a zoom that is still going on
    const at = here();
    if (!at || (at.index === anchor.current.page && Math.abs(at.offset - anchor.current.offset) < 0.004)) return;
    anchor.current = { page: at.index, offset: at.offset, top: 0 };
    setPage(at.index);
    remember({ page: at.index, page_offset: at.offset, scroll_y: 0 });
  };
  const reader = () => { moved.current = true; };

  // The fingers move the zoom on the screen; where they were stays under them.
  useLayoutEffect(() => {
    const now = gesture.current, element = box.current;
    if (live === null || !now || !element) return;
    element.scrollLeft = now.cx * live - now.x;
    element.scrollTop = now.cy * live - now.y;
  }, [live]);
  const zoomNow = useRef(zoom);
  zoomNow.current = zoom;
  const sourceNow = useRef(source.source);
  sourceNow.current = source.source;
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
  finish.current = keep => {
    clearTimeout(wheeling.current);
    const now = gesture.current, final = liveNow.current;
    if (!now) return;
    // Only the source that the fingers were on: a zoom that ends after another source came keeps nothing.
    if (!keep || now.source !== source.source) { drop.current(); requestAnimationFrame(align); return; }
    gesture.current = null;
    liveNow.current = null;
    const changed = final !== null && Math.abs(final - zoom) >= 0.01;
    const at = changed ? here() : null;
    if (changed) {   // one change for the whole gesture: the zoom and the place it ended at
      if (at) { anchor.current = { page: at.index, offset: at.offset, top: 0 }; setPage(at.index); }
      remember({ zoom: Math.round(final! * 100) / 100, ...(at ? { page: at.index, page_offset: at.offset, scroll_y: 0 } : {}) });
    }
    setLive(null);
    if (!changed) { moved.current = false; requestAnimationFrame(align); }   // as it was before the fingers came
  };
  useEffect(() => {
    const element = box.current!;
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
  }, []);

  const step = (direction: 1 | -1) => {
    const next = direction > 0 ? ZOOMS.find(value => value > zoom) : ZOOMS.findLast(value => value < zoom);
    if (next) remember({ zoom: next });
  };

  return (
    <section className="pattern-pages" aria-label={t('projectPattern')}>
      <div className="pattern-bar">
        {sources.length > 1 && (
          <div className="pattern-source" role="group" aria-label={t('projectPattern')}>
            {sources.map(item => (
              <button type="button" key={item.source} aria-pressed={item === source}
                onClick={() => { if (item !== source) remember({ source: item.source, page: 0, page_offset: 0, scroll_y: 0 }); }}>
                {t(item.source === 'pdf' ? 'pdfView' : item.source === 'images' ? 'imagesView' : 'readingTextView')}
              </button>
            ))}
          </div>
        )}
        <span className="pattern-count">{isText ? t(`textState_${source.origin ?? 'original'}`) : `${fill(t('projectPage'), { n: page + 1 })} / ${source.pages.length}`}</span>
        <button type="button" className="project-icon-button" onClick={() => step(-1)} disabled={zoom <= ZOOMS[0]!} aria-label={t('projectZoomOut')}><ZoomOut size={18} /></button>
        <span className="pattern-zoom" data-zoom={shown}>{Math.round(shown * 100)}%</span>
        <button type="button" className="project-icon-button" onClick={() => step(1)} disabled={zoom >= ZOOMS.at(-1)!} aria-label={t('projectZoomIn')}><ZoomIn size={18} /></button>
        {actions}
      </div>
      <div ref={box} className="pattern-scroll" tabIndex={0} onScroll={scrolled}
        onWheel={reader} onTouchStart={reader} onPointerDown={reader} onKeyDown={reader}>
        <div ref={list} key={source.source} className={`pattern-list ${isText ? 'pattern-list--text' : ''}`}
          style={isText ? { '--reader-size': `${18 * shown}px` } as CSSProperties : { width: `calc(min(100%, 900px) * ${shown})` }}>
          {isText ? <PinnedText projectId={projectId} file={source.original!} source={source} t={t} /> : source.pages.map((file, index) => <PinnedPage key={file.id} projectId={projectId} file={file} number={index + 1} t={t} />)}
        </div>
      </div>
    </section>
  );
}
