// ST-160: a pattern added to a project, read from the version it was pinned to when it was added, never from the
// pattern as it is now: its pages or text, and its approved written pattern and charts when that version has them.
// It has its own place, kept and saved like the project's own; the project's own pattern, steps, cues, bookmarks,
// shortcuts and counts stay as they are. Fullscreen is the project's own, with the same tap and way out.
import { useEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from 'react';
import { BookOpenText, Trash2 } from 'lucide-react';
import { useApp } from './app.ts';
import { useQuestions } from '../components/dialog.tsx';
import { isCurrent } from '../offline/visit.ts';
import { keptAdded, useKeepState } from '../offline/keep.ts';
import { ApiError, linkPlace, loadAddedPattern, readPlace, removeProjectPattern, renderAddedPages, type AddedDetail } from './api.ts';
import PatternPages from './PatternPages.tsx';
import NativeReader, { startPlace, useNativeIndex } from './NativeReader.tsx';
import { check, startOf } from './nativeNav.ts';
import ChartReader, { useChartIndexes } from './ChartReader.tsx';
import { checkChart, firstChartPlace } from './chartNav.ts';
import { fill, type Translate } from './text.ts';
import type { ChartPlace, NativePlace, ProjectPattern, ReadingPlace } from './types.ts';

export default function AddedPattern({ projectId, link, online, onRemoved, onPages, immersive, onImmersive, enter, exit, t }: {
  projectId: string; link: ProjectPattern; online: boolean; onRemoved: () => void;
  /** Whether its pages are what is shown: then the way into and out of fullscreen sits in their bar. */
  onPages: (pages: boolean) => void;
  immersive: boolean; onImmersive: () => void; enter: ReactNode; exit: ReactNode; t: Translate;
}) {
  const { user, visit } = useApp();
  const { ask } = useQuestions();
  const [detail, setDetail] = useState<AddedDetail | null>(null);
  const [problem, setProblem] = useState('');
  const [preparing, setPreparing] = useState(false);
  const [onDevice, setOnDevice] = useState(false);
  const [jump, setJump] = useState(0);
  const keeping = useKeepState(projectId);
  const pinned = useMemo(() => ({ project: projectId, pattern: link.id }), [projectId, link.id]);
  const place = useMemo(() => linkPlace(user.id, projectId, link.id), [user.id, projectId, link.id]);
  // The place as it is now, so that a zoom, another source or a page shows at once and its saving can be seen.
  const view = useSyncExternalStore(place.subscribe, place.view);

  useEffect(() => {
    let current = true;
    setDetail(null); setProblem('');
    // What waits on this device is read first, so that the place shown already has it (as for the project's own).
    const take = async (found: AddedDetail, local: boolean) => {
      await place.ready;
      if (!current) return;
      if (local) place.restore(readPlace(found.position)); else place.accept(readPlace(found.position));
      setDetail(found);
      setJump(count => count + 1);
    };
    // The copy on this device first, if it has this one; then the server, which may know of a newer place.
    keptAdded(user.id, projectId, link.id).then(async found => {
      if (current) setOnDevice(Boolean(found));
      if (found) await take(found, true);
      else if (!online && current) setProblem('projectAddedNotKept');
    }, () => undefined)
      .then(() => (online ? loadAddedPattern(projectId, link.id).then(found => take(found, false)) : undefined))
      .catch(error => { if (current) setProblem(error instanceof ApiError && error.status === 404 ? 'projectAddedGone' : online ? 'projectActionFailed' : 'projectAddedNotKept'); });
    return () => { current = false; };
  }, [user.id, projectId, link.id, online, place, keeping.state]);

  const revision = detail?.revision;
  const sources = (revision?.sources ?? []).filter(item => item.pages.length > 0 || (item.source === 'text' && item.original));
  const pdf = revision?.sources.find(item => item.source === 'pdf');
  const needsPages = online && Boolean(pdf?.original?.available && pdf.pages.length === 0);
  useEffect(() => {
    if (!needsPages) return;
    setPreparing(true);
    renderAddedPages(projectId, link.id).then(setDetail, () => setProblem('projectPagesFailed')).finally(() => setPreparing(false));
  }, [needsPages, projectId, link.id]);

  // Its approved written pattern and charts, read from exactly this version's files, as the project's own are.
  const nativeFile = revision?.native ?? null;
  const { index: nativeIndex, problem: nativeProblem } = useNativeIndex(pinned, nativeFile?.file, online);
  const chartFiles = revision?.charts ?? [];
  const chartIndexes = useChartIndexes(pinned, chartFiles, online);
  const [chartFocus, setChartFocus] = useState<string | null>(null);
  const value = view.value;
  const chartSaved = value?.chart || '';
  const chartReading = chartFocus !== null || Boolean(chartSaved && chartSaved.view === 'chart');
  const chartId = chartFocus ?? (chartSaved ? chartSaved.document : chartFiles[0]?.sha256);
  const chartFile = chartFiles.find(file => file.sha256 === chartId);
  const kept = value?.native || '';
  const reading = !chartReading && Boolean(nativeFile && kept && kept.view === 'native');
  const start = nativeIndex && reading ? startPlace(nativeIndex, kept) : null;
  const chartHidden = (at: ReadingPlace) => {
    if (!at.chart || !chartIndexes.has(at.chart.document)) return '' as const;
    const index = chartIndexes.get(at.chart.document);
    return index === undefined || (index && checkChart(index, at.chart, true)) ? { ...at.chart, view: 'source' as const } : '' as const;
  };
  const nativeHidden = (at: ReadingPlace) => at.native && (nativeIndex === undefined || (nativeIndex && check(nativeIndex, at.native, 'position')))
    ? { ...at.native, view: 'source' as const } : '' as const;
  const readChartAt = (next: ChartPlace) => {
    const now = place.view().value, index = chartIndexes.get(next.document);
    if (now && index && checkChart(index, next, true)) {
      setChartFocus(next.document);
      place.edit({ ...now, native: nativeHidden(now), chart: { ...next, view: 'chart' } });
    }
  };
  const openChart = (sha: string) => {
    setChartFocus(sha);
    const now = place.view().value, index = chartIndexes.get(sha);
    if (!now || !index) return;
    if (now.chart && now.chart.document === sha) {
      const known = checkChart(index, now.chart, true);
      if (known) readChartAt(known);
    } else {
      const size = Array.from({ length: Math.max(index.doc.review.sizes.set.length, 1) }, (_, i) => i)
        .map(i => firstChartPlace(index, i)).find(Boolean);
      if (size) readChartAt(size);
    }
  };
  const closeChart = () => {
    setChartFocus(null);
    const now = place.view().value;
    if (now) place.edit({ ...now, chart: chartHidden(now), native: nativeHidden(now) });
  };
  const showNative = (on: boolean) => {
    const now = place.view().value;
    if (!now || !nativeFile) return;
    setChartFocus(null);
    const current = now.native || null;
    if (on) {
      const first = current ?? (nativeIndex ? startOf(nativeIndex, 0, 'native') : null);
      if (first) place.edit({ ...now, chart: chartHidden(now), native: { ...first, view: 'native' } });
    } else if (current) {
      const known = nativeIndex && check(nativeIndex, current, 'position');
      place.edit({ ...now, native: known ? { ...known, view: 'source' } : nativeIndex ? '' : { ...current, view: 'source' } });
    }
  };
  const readAt = (next: NativePlace) => {
    const now = place.view().value;
    if (now) { setChartFocus(null); place.edit({ ...now, chart: chartHidden(now), native: { ...next, view: 'native' } }); }
  };

  const pages = Boolean(detail && value) && !problem && !preparing && !chartReading && !reading && sources.length > 0;
  useEffect(() => { onPages(pages); }, [pages, onPages]);
  useEffect(() => () => onPages(false), [onPages]);

  const remove = async () => {
    if (!await ask({ text: fill(t('projectAddedRemoveConfirm'), { name: link.title }), confirm: t('remove'), danger: true }) || !isCurrent(visit)) return;
    try {
      await removeProjectPattern(projectId, link.id);
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 404)) { setProblem('projectActionFailed'); return; }   // gone already
    }
    onRemoved();
  };

  return (
    <div className="added-pattern" data-added-pattern={link.id} data-added-save={view.state}>
      <div className="added-pattern-about">
        <span>{fill(t('projectPinned'), { n: link.number })}</span>
        {link.pattern_deleted && <span data-added-deleted>{t('projectAddedDeleted')}</span>}
        {online && (keeping.state === 'ready' || keeping.state === 'partial') && !onDevice && <span data-added-not-kept>{t('projectAddedNotKept')}</span>}
        {online && <button type="button" className="project-button" data-added-remove onClick={() => void remove()} aria-label={t('projectAddedRemove')}
          title={t('projectAddedRemove')}><Trash2 size={14} aria-hidden="true" /> <span className="added-pattern-remove-text">{t('projectAddedRemove')}</span></button>}
      </div>
      {(chartFiles.length > 0 || nativeFile) && value && <div className="crafting-bar"><div className="crafting-tools" role="group" aria-label={t('craftingTools')}>
        {chartFiles.map(file => <button type="button" key={file.sha256} className="project-button" data-added-chart={file.position}
          disabled={chartIndexes.get(file.sha256) === undefined}
          aria-pressed={chartReading && chartId === file.sha256} onClick={() => openChart(file.sha256)}>{file.title || fill(t('chartNumbered'), { n: file.position + 1 })}</button>)}
        {chartReading && <button type="button" className="project-button" data-added-chart-close onClick={closeChart}>{t('readerShowPages')}</button>}
        {nativeFile && <button type="button" className="project-button" aria-pressed={reading} disabled={!reading && !kept && !nativeIndex}
          data-added-native={reading ? 'native' : 'source'} onClick={() => showNative(!reading)}>
          <BookOpenText size={16} /> {t(reading ? 'readerShowPages' : 'readerShow')}</button>}
      </div></div>}
      {view.rejected && <p className="project-error" role="alert">{t('placeRefused')} <button type="button" onClick={place.retry}>{t('saveRetryNow')}</button></p>}
      {view.state === 'conflict' && (
        <div className="project-question" role="alert" data-added-conflict>
          <p>{t('conflictPlace')} {view.theirs?.section}</p>
          <div>
            <button type="button" className="project-button" onClick={() => place.resolve(view.value!)}>{t('conflictPlaceMine')}</button>
            <button type="button" className="project-button" onClick={() => { place.resolve(view.theirs!); setJump(count => count + 1); }}>{t('conflictPlaceTheirs')}</button>
          </div>
        </div>
      )}
      {!pages && exit && <div className="pattern-bar focus-row">{exit}</div>}
      {problem ? <p className="pattern-none" role="alert">{t(problem)}</p>
        : !detail || !value || preparing ? <p className="pattern-none" role="status">{t(preparing ? 'projectPreparing' : 'readerLoading')}</p>
          : chartReading ? (chartFile ? <ChartReader key={chartFile.sha256} project={pinned} file={chartFile} index={chartIndexes.get(chartFile.sha256)}
            saved={chartSaved && chartSaved.document === chartFile.sha256 ? chartSaved : ''} onPlace={readChartAt} t={t} />
            : <p role="alert" data-chart-unavailable>{t('projectChartUnavailable')}</p>)
            : reading ? (
              nativeIndex === undefined ? <p className="pattern-none" role="status">{t('readerLoading')}</p>
                : !nativeIndex ? <div className="pattern-none" role="alert" data-native-problem={nativeProblem || 'missing'}>
                  <p>{t(`readerProblem_${nativeProblem || 'missing'}`)}</p>
                  <button type="button" className="project-button" onClick={() => showNative(false)}>{t('readerShowPages')}</button>
                </div>
                : start?.stale ? <div className="project-question" role="alert" data-native-stale>
                  <p>{t('readerPlaceStale')}</p>
                  <div><button type="button" className="project-button" onClick={() => start.place && readAt(start.place)}>{t('readerFromStart')}</button></div>
                </div>
                : start?.place && <NativeReader index={nativeIndex} place={start.place} onPlace={readAt} native={nativeFile} project={pinned} pages={pdf?.pages} t={t} />)
              : sources.length > 0 ? <PatternPages projectId={pinned} sources={sources} place={place} jump={jump} t={t}
                actions={<>{enter}{exit}</>} immersive={immersive} onImmersive={onImmersive} />
                : <p className="pattern-none" role="alert">{t(pdf ? 'projectFileMissing' : 'projectNoFiles')}</p>}
    </div>
  );
}
