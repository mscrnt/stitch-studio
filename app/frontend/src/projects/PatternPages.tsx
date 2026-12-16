import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ZoomIn, ZoomOut } from 'lucide-react';
import { usePinnedFile } from '../offline/keep.ts';
import { useStatus } from '../offline/Offline.tsx';
import type { DraftSync } from './sync.ts';
import { fill, type Translate } from './text.ts';
import type { PinnedFile, PinnedSource, ReadingPlace } from './types.ts';

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3, 4];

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

/**
 * The pinned pages, kept at the reader's place.
 *
 * The place is a page plus a fraction of its height, so it means the same on
 * every screen and zoom. Until the reader moves, the place is applied again
 * whenever a page finishes loading and shifts the ones below it.
 */
export default function PatternPages({ projectId, sources, place, jump, t }: {
  projectId: string; sources: PinnedSource[]; place: DraftSync<ReadingPlace>; jump: number; t: Translate;
}) {
  const box = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const moved = useRef(false);
  const saved = place.view().value!;
  const source = sources.find(item => item.source === saved.source) ?? sources[0]!;
  const zoom = saved.zoom;
  const anchor = useRef({ page: saved.page, offset: saved.page_offset, top: saved.scroll_y });
  const [page, setPage] = useState(saved.page);

  const align = useCallback(() => {
    const target = list.current?.children[anchor.current.page] as HTMLElement | undefined;
    if (!box.current || !target) return;
    const { page: index, offset, top } = anchor.current;
    box.current.scrollTop = index === 0 && offset === 0 ? top : target.offsetTop + offset * target.offsetHeight;
  }, []);

  useLayoutEffect(() => {
    const value = place.view().value!;
    anchor.current = { page: value.page, offset: value.page_offset, top: value.scroll_y };
    moved.current = false;
    setPage(value.page);
    align();
  }, [jump, source, place, align]);

  useEffect(() => {
    const observer = new ResizeObserver(align);
    observer.observe(list.current!);
    observer.observe(box.current!);
    return () => observer.disconnect();
  }, [align]);

  const remember = (change: Partial<ReadingPlace>) => place.edit({ ...place.view().value!, source: source.source, ...change });

  const scrolled = () => {
    if (!moved.current || !box.current || !list.current) return;   // our own alignment, not the reader
    const top = box.current.scrollTop;
    const pages = Array.from(list.current.children) as HTMLElement[];
    const index = Math.max(0, pages.findLastIndex(item => item.offsetTop <= top + 1));
    const current = pages[index]!;
    const offset = Math.round(Math.min(1, Math.max(0, (top - current.offsetTop) / current.offsetHeight)) * 1000) / 1000;
    if (index === anchor.current.page && Math.abs(offset - anchor.current.offset) < 0.004) return;
    anchor.current = { page: index, offset, top: 0 };
    setPage(index);
    remember({ page: index, page_offset: offset, scroll_y: 0 });
  };
  const reader = () => { moved.current = true; };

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
                {t(item.source === 'pdf' ? 'pdfView' : 'imagesView')}
              </button>
            ))}
          </div>
        )}
        <span className="pattern-count">{fill(t('projectPage'), { n: page + 1 })} / {source.pages.length}</span>
        <button type="button" className="project-icon-button" onClick={() => step(-1)} disabled={zoom <= ZOOMS[0]!} aria-label={t('projectZoomOut')}><ZoomOut size={18} /></button>
        <span className="pattern-zoom">{Math.round(zoom * 100)}%</span>
        <button type="button" className="project-icon-button" onClick={() => step(1)} disabled={zoom >= ZOOMS.at(-1)!} aria-label={t('projectZoomIn')}><ZoomIn size={18} /></button>
      </div>
      <div ref={box} className="pattern-scroll" tabIndex={0} onScroll={scrolled}
        onWheel={reader} onTouchStart={reader} onPointerDown={reader} onKeyDown={reader}>
        <div ref={list} className="pattern-list" style={{ width: `calc(min(100%, 900px) * ${zoom})` }}>
          {source.pages.map((file, index) => <PinnedPage key={file.id} projectId={projectId} file={file} number={index + 1} t={t} />)}
        </div>
      </div>
    </section>
  );
}
