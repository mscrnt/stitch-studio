/** Read immutable chart files of this project, from the device or the owner-checked asset route. */
import { useEffect, useState } from 'react';
import ChartGrid, { ChartRows } from '../library/ChartGrid.tsx';
import { operationName, textsById } from '../library/chartModel.ts';
import { currentUser } from '../offline/session.ts';
import { deviceStore } from '../offline/store.ts';
import { isCurrent, type Visit } from '../offline/visit.ts';
import { usePinnedFile } from '../offline/keep.ts';
import { fetchAsset, pinnedKey, pinnedProject, type Pinned } from './api.ts';
import { useApp } from './app.ts';
import { atCell, checkChart, firstChartPlace, moveChart, readChart, sizeAllowed, turns, type ChartIndex } from './chartNav.ts';
import { fill, type Translate } from './text.ts';
import type { ChartFile, ChartPlace } from './types.ts';

export type ChartIndexes = Map<string, ChartIndex | null | undefined>;
export function useChartIndexes(project: Pinned, files: ChartFile[], online: boolean): ChartIndexes {
  const user = currentUser();
  const { visit } = useApp();
  const identity = `${user}:${pinnedKey(project)}:${files.map(file => `${file.sha256}:${file.size}`).join(',')}`;
  const [state, setState] = useState<{ identity: string; visit: Visit | null; indexes: ChartIndexes }>({ identity: '', visit: null, indexes: new Map() });
  useEffect(() => {
    const control = new AbortController();
    // A connection change does not discard already hash-checked immutable bytes.
    setState(value => value.identity === identity && value.visit === visit ? value : { identity, visit, indexes: new Map(files.map(file => [file.sha256, undefined])) });
    const load = async () => {
      for (const chart of files) {
        if (control.signal.aborted || !isCurrent(visit)) return;
        if (state.visit === visit && state.identity === identity && state.indexes.get(chart.sha256)) continue;
        let index: ChartIndex | null = null;
        try {
          const copy = user ? await deviceStore.asset(user, pinnedProject(project), chart.file.id).catch(() => null) : null;
          if (copy) {
            try { index = await readChart(copy.data, chart.sha256, chart.size); } catch { /* try the server's exact bytes */ }
          }
          if (!index) {
            const { data } = await fetchAsset(project, chart.file.id, control.signal);
            index = await readChart(data, chart.sha256, chart.size);
          }
        } catch { /* a missing or damaged file stays unavailable */ }
        if (control.signal.aborted || !isCurrent(visit)) return;
        setState(value => ({ identity, visit, indexes: new Map(value.visit === visit && value.identity === identity ? value.indexes : []).set(chart.sha256, index) }));
      }
    };
    void load();
    return () => control.abort();
  }, [identity, online, visit]);
  return state.visit === visit && state.identity === identity ? state.indexes : new Map(files.map(file => [file.sha256, undefined]));
}

export function chartPlaceName(indexes: ChartIndexes, place: ChartPlace, t: Translate): string | null {
  const index = indexes.get(place.document), known = index && checkChart(index, place);
  if (!index || !known) return null;
  const row = index.doc.review.rows.find(item => item.row === place.row);
  return `${index.doc.review.title || t('projectChart')} · ${fill(t(row?.printed === null ? 'chartRowDrawn' : 'chartRowPrinted'), { n: row?.printed ?? place.row })}`
    + ` · ${fill(t('projectChartColumn'), { n: place.column })} · ${index.doc.review.sizes.set[place.size] ?? t('nativeOneSize')}`;
}

export default function ChartReader({ project, file, index, saved, onPlace, t }: {
  project: Pinned; file: ChartFile; index: ChartIndex | null | undefined; saved: ChartPlace | ''; onPlace: (place: ChartPlace) => void; t: Translate;
}) {
  const preview = usePinnedFile(project, file.preview.id);
  const source = usePinnedFile(project, file.source?.id ?? null);
  return <ChartReading file={file} index={index} saved={saved} onPlace={onPlace} t={t} preview={preview ?? null} source={source ?? null} />;
}

/** The same native chart reader for a frozen share, a preview or a project. Navigation alone writes nothing. */
export function ChartReading({ file, index, saved, onPlace, t, preview, source }: {
  file: Pick<ChartFile, 'title' | 'source' | 'schema'>; index: ChartIndex | null | undefined; saved: ChartPlace | '';
  onPlace: (place: ChartPlace) => void; t: Translate; preview: string | null; source: string | null;
}) {
  const [sizeQuestion, setSizeQuestion] = useState<{ size: number; place: ChartPlace | null } | null>(null);
  const [notice, setNotice] = useState('');
  if (index === undefined) return <p role="status">{t('readerLoading')}</p>;
  if (!index) return <p role="alert" data-chart-unavailable>{t('projectChartUnavailable')}</p>;
  const firstSize = Array.from({ length: Math.max(index.doc.review.sizes.set.length, 1) }, (_, i) => i).find(size => sizeAllowed(index, size)) ?? 0;
  const place = saved ? checkChart(index, saved, true) : firstChartPlace(index, firstSize);
  const { doc } = index;
  if (!place) return <div role="alert" data-chart-stale><p>{t('projectChartStale')}</p>
    <button type="button" className="project-button" onClick={() => { const start = firstChartPlace(index, firstSize); if (start) onPlace(start); }}>{t('readerFromStart')}</button></div>;
  const row = doc.review.rows.find(item => item.row === place.row);
  const repeatName = (id: string) => index.repeats.find(item => item.id === id)!;
  const words = textsById(doc), sizes = doc.review.sizes.set;
  const next = moveChart(index, place, 1), previous = moveChart(index, place, -1);
  return <section className="native-reader" data-chart-reader data-chart-where={`${place.size}:${place.row}:${place.column}`}>
    <h3>{file.title || t('projectChart')}</h3><p className="project-hint">{t(file.schema === 'stitch-chart-transfer' ? 'passReviewedBefore' : 'projectChartReviewed')}</p>
    {sizes.length > 1 && <label className="project-field"><span>{t('chartSizes')}</span>
      <select aria-label={t('chartSizes')} value={place.size} onChange={event => {
        const size = Number(event.target.value), at = checkChart(index, { ...place, size }, true);
        if (at) onPlace(at); else setSizeQuestion({ size, place: firstChartPlace(index, size) });
      }}>{sizes.map((name, size) => <option key={name} value={size} disabled={!sizeAllowed(index, size)}>{name}</option>)}</select></label>}
    {sizeQuestion && <div className="project-question" role="alert" data-chart-size-question><p>{t('projectChartSizeQuestion')}</p>
      <button type="button" className="project-button" disabled={!sizeQuestion.place} onClick={() => { if (sizeQuestion.place) onPlace(sizeQuestion.place); setSizeQuestion(null); }}>{t('readerFromStart')}</button>
      <button type="button" className="project-button" onClick={() => setSizeQuestion(null)}>{t('cancel')}</button></div>}
    <p>{fill(t(row?.printed === null ? 'chartRowDrawn' : 'chartRowPrinted'), { n: row?.printed ?? place.row })} · {row?.side.toUpperCase()} · {t(`chartDirection_${row?.direction}`)}</p>
    <div className="extract-actions">
      <button className="project-button" type="button" disabled={!previous} onClick={() => previous && onPlace(previous)}>{t('projectChartPreviousCell')}</button>
      <button className="project-button" type="button" disabled={!next} onClick={() => next && onPlace(next)}>{t('projectChartNextCell')}</button>
      {([-1, 1] as const).map(direction => <button key={direction} className="project-button" type="button" disabled={!moveChart(index, place, direction, true)}
        onClick={() => { const at = moveChart(index, place, direction, true); if (at) onPlace(at); }}>{t(direction > 0 ? 'projectChartNextRow' : 'projectChartPreviousRow')}</button>)}
    </div>
    <ChartGrid doc={doc} t={t} label={file.title || t('projectChart')} selected={[place.row, place.column]} onSelect={cell => {
      const at = atCell(index, place.size, cell[0], cell[1], place);
      if (at) { setNotice(''); onPlace(at); } else setNotice(t('readerNotWorked'));
    }} />
    {notice && <p role="status">{notice}</p>}
    {place.repeats.map(step => {
      const repeat = repeatName(step.id), count = turns(index, repeat, place.size);
      return <div className="native-form" key={step.id} data-chart-repeat={step.id}>
        <span>{step.id} · {t(`chartAxis_${repeat.axis}`)} · {step.turn + 1} / {count.known ? count.count : t('chartTimesUnknown')}</span>
        <button className="project-button" type="button" disabled={step.turn === 0} onClick={() => onPlace({ ...place, repeats: place.repeats.map(item => item.id === step.id ? { ...item, turn: item.turn - 1 } : item) })}>{t('projectChartPreviousTurn')}</button>
        <button className="project-button" type="button" disabled={step.turn + 1 >= count.count} onClick={() => onPlace({ ...place, repeats: place.repeats.map(item => item.id === step.id ? { ...item, turn: item.turn + 1 } : item) })}>{t('projectChartNextTurn')}</button>
      </div>;
    })}
    <details className="iw-details"><summary>{t('chartLegend')}</summary><ul>{doc.review.legend.map(entry => <li key={entry.id}>
      <strong>{entry.key}</strong> {entry.label ? words.get(entry.label) : t(`chartKind_${entry.kind}`)}
      {entry.kind === 'symbol' && ` · ${operationName(entry[row?.side ?? 'rs'] ?? '?', doc.review.terminology)}`}
    </li>)}</ul></details>
    <details className="iw-details"><summary>{t('chartSourceCrop')}</summary>{preview ? <img className="chart-crop" src={preview} alt={t('chartSourceCrop')} /> : <p>{t('projectChartUnavailable')}</p>}
      {source && file.source && <a href={source} download={file.source.filename} data-chart-source-file>{t('readerSourceFile')}</a>}</details>
    <details className="iw-details"><summary>{t('chartRowsWritten')}</summary><ChartRows doc={doc} t={t} /></details>
  </section>;
}
