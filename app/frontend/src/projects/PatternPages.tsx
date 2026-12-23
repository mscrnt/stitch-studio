import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import { ZoomIn, ZoomOut } from 'lucide-react';
import { usePinnedFile, usePinnedText } from '../offline/keep.ts';
import type { Pinned } from './api.ts';
import { useStatus } from '../offline/Offline.tsx';
import PatternText from '../library/PatternText.tsx';
import { useReadingControls } from '../reading/Immersive.tsx';
import { useContentTap } from '../reading/tap.ts';
import { stepZoom, useZoomGesture, ZOOMS } from '../reading/zoom.ts';
import { plainWords } from './anchors.ts';
import type { DraftSync } from './sync.ts';
import { fill, type Translate } from './text.ts';
import type { PinnedFile, PinnedSource, ReadingPlace } from './types.ts';
import '../reading/reading.css';

function PinnedPage({ projectId, file, number, t }: { projectId: Pinned; file: PinnedFile; number: number; t: Translate }) {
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

function PinnedText({ projectId, file, source, t }: { projectId: Pinned; file: PinnedFile; source: PinnedSource; t: Translate }) {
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
export function TextParts({ projectId, source, onParts }: { projectId: Pinned; source: PinnedSource; onParts: (parts: string[] | null | undefined) => void }) {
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
export default function PatternPages({ projectId, sources, place, jump, mark = null, actions = null, immersive = false, onImmersive, t }: {
  /** ST-160: or a pattern added to the project, read from its own pinned version. */
  projectId: Pinned; sources: PinnedSource[]; place: DraftSync<ReadingPlace>; jump: number; t: Translate;
  /** The place of the chosen working step: outlined, and the pattern itself stays as it is. */
  mark?: { source: string; page: number } | null;
  /** Reading controls of the workbench, at the end of the bar. */
  actions?: ReactNode;
  /** Whether the pattern has the whole screen now: the bar then lies over it and goes away by itself. */
  immersive?: boolean;
  /** A tap on the pattern itself asks for the whole screen. */
  onImmersive?: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const bar = useRef<HTMLDivElement>(null);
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
  const busyNow = useRef<() => boolean>(() => false);

  const remember = (change: Partial<ReadingPlace>) => place.edit({ ...place.view().value!, source: source.source, ...change });

  /** The page and the part of it at the top of the box now, or null where there is none to name. */
  const here = () => {
    if (!box.current || !list.current) return null;
    const top = box.current.scrollTop;
    const pages = partsNow.current();
    if (!pages.length) return null;
    const index = Math.max(0, pages.findLastIndex(item => item.offsetTop <= top + 1));
    const current = pages[index]!;
    if (index > 9999) return null;   // beyond what a place can name
    return { index, offset: Math.round(Math.min(1, Math.max(0, (top - current.offsetTop) / current.offsetHeight)) * 1000) / 1000 };
  };

  const align = useCallback(() => {
    const target = partsNow.current().at(anchor.current.page);
    if (!box.current || !target || busyNow.current()) return;
    const { page: index, offset, top } = anchor.current;
    box.current.scrollTop = index === 0 && offset === 0 ? top : target.offsetTop + offset * target.offsetHeight;
  }, []);

  // Two fingers, a trackpad pinch and what they keep: the same reading gestures as in the library (reading/zoom.ts).
  const { shown, busy, drop } = useZoomGesture({
    box, zoom, source: source.source, moved, align,
    keep: next => {   // one change for the whole gesture: the zoom and the place it ended at
      const at = here();
      if (at) { anchor.current = { page: at.index, offset: at.offset, top: 0 }; setPage(at.index); }
      remember({ zoom: next, ...(at ? { page: at.index, page_offset: at.offset, scroll_y: 0 } : {}) });
    },
  });
  busyNow.current = busy;

  // A zoom still going on belongs to what was shown before a jump or another source: it ends here and keeps nothing.
  useLayoutEffect(() => { drop(); }, [jump, source.source, drop]);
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

  const scrolled = () => {
    if (!moved.current || busy()) return;   // our own alignment, or a zoom that is still going on
    const at = here();
    if (!at || (at.index === anchor.current.page && Math.abs(at.offset - anchor.current.offset) < 0.004)) return;
    anchor.current = { page: at.index, offset: at.offset, top: 0 };
    setPage(at.index);
    remember({ page: at.index, page_offset: at.offset, scroll_y: 0 });
  };
  const reader = () => { moved.current = true; };

  // The pattern itself asks for the whole screen, by the one tap that both readers share (reading/tap.ts).
  const controls = useReadingControls(immersive, bar);
  useContentTap(box, () => { if (immersive) controls.toggle(); else onImmersive?.(); }, immersive || Boolean(onImmersive));

  const step = (direction: 1 | -1) => {
    const next = stepZoom(zoom, direction);
    if (next) remember({ zoom: next });
  };

  return (
    <section className="pattern-pages" aria-label={t('projectPattern')}>
      <div ref={bar} className={`pattern-bar${immersive ? ' pattern-bar--over' : ''}`} {...(immersive ? controls.barProps : {})}>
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
