/** Explicit chart choices and the same native reader for previews, shares and Community. Nothing here saves a project place. */
import { useEffect, useState } from 'react';
import { fetchFile, listRevisions } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { isCurrent } from '../offline/visit.ts';
import { ChartReading } from '../projects/ChartReader.tsx';
import { chartIndex, readChart, type ChartIndex } from '../projects/chartNav.ts';
import type { ChartPlace } from '../projects/types.ts';
import { readApprovedChart, revisionCharts, type ChartDocument, type ChartSummary } from './charts.ts';
import { Field } from '../stash/parts.tsx';

export interface ChartChosen { revision: string; position: number; explanations: Record<string, string> }
export interface PassedChart {
  position?: number; schema: 'stitch-chart-transfer'; version: 1; sha256: string; size: number; title: string;
  preview_sha256: string; preview_size: number; advisory: number; document?: ChartDocument;
}

export function ChartChoice({ recipe, value, onChange }: { recipe: string; value: ChartChosen[]; onChange: (value: ChartChosen[]) => void }) {
  const { t, visit } = useApp();
  const [offered, setOffered] = useState<{ revision: string; number: number; chart: ChartSummary }[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [corrections, setCorrections] = useState<Record<string, { id: string; text: string }[]>>({});
  useEffect(() => {
    let current = true;
    setOffered(null); setFailed(false); setCorrections({});
    listRevisions(recipe).then(async answer => {
      const rows = await Promise.all(answer.revisions.filter(item => item.charts).map(async revision => {
        const charts = await revisionCharts(recipe, revision.id);
        return charts.items.map(chart => ({ revision: revision.id, number: revision.number, chart }));
      }));
      const seen = new Set<string>();
      const unique = rows.flat().filter(item => { if (seen.has(item.chart.sha256)) return false; seen.add(item.chart.sha256); return true; });
      if (current && isCurrent(visit)) setOffered(unique);
    }).catch(() => { if (current && isCurrent(visit)) setFailed(true); });
    return () => { current = false; };
  }, [recipe, visit]);
  useEffect(() => {
    let current = true;
    for (const choice of value) {
      const key = `${choice.revision}:${choice.position}`;
      if (corrections[key]) continue;
      readApprovedChart(recipe, choice.revision, choice.position).then(answer => {
        if (current && isCurrent(visit)) setCorrections(now => ({ ...now, [key]: answer.document.review.cells.map(cell => ({
          id: `${cell.row}:${cell.column}`, text: `${cell.row}:${cell.column}`,
        })) }));
      }).catch(() => { if (current && isCurrent(visit)) setFailed(true); });
    }
    return () => { current = false; };
  }, [recipe, value.map(item => `${item.revision}:${item.position}`).join(','), visit]);
  if (!offered?.length && !failed) return null;
  return <fieldset className="shared-choices" data-chart-choice><legend>{t('chartPassChoice')}</legend>
    <p className="project-hint">{t('chartPassChoiceHint')}</p>
    {failed && <p role="alert">{t('passLoadFailed')}</p>}
    {offered?.map(({ revision, number, chart }) => {
      const picked = value.find(item => item.revision === revision && item.position === chart.position);
      const key = `${revision}:${chart.position}`;
      return <div key={key}>
        <label className="project-check"><input type="checkbox" checked={Boolean(picked)} data-chart-pick={key}
          disabled={!picked && value.length >= 12} onChange={() => onChange(picked ? value.filter(item => item !== picked)
            : [...value, { revision, position: chart.position, explanations: {} }])} />
          <span>{fill(t('chartPassVersion'), { n: number, title: chart.title || fill(t('chartNumbered'), { n: chart.position + 1 }) })}</span></label>
        {picked && corrections[key]?.map(item => <Field key={item.id} label={fill(t('chartPassExplain'), { cell: item.text })}>
          <textarea rows={2} maxLength={500} value={picked.explanations[item.id] ?? ''} data-chart-explain={item.id}
            onChange={event => onChange(value.map(choice => choice === picked ? { ...choice, explanations: { ...choice.explanations, [item.id]: event.target.value } } : choice))} />
        </Field>)}
      </div>;
    })}
    {value.length > 0 && <p className="project-note" data-chart-source-warning>{t('chartPassSource')}</p>}
  </fieldset>;
}

export function PassedCharts({ charts, address, cropAddress, load }: {
  charts?: PassedChart[]; address?: (position: number) => string; cropAddress?: (position: number) => string;
  load?: (address: string) => Promise<ArrayBuffer>;
}) {
  return <>{charts?.map((chart, position) => <PassedChartReader key={`${chart.sha256}:${address?.(chart.position ?? position) ?? ''}`} chart={chart}
    address={address?.(chart.position ?? position)} cropAddress={cropAddress?.(chart.position ?? position)} load={load} />)}</>;
}

function PassedChartReader({ chart, address, cropAddress, load }: {
  chart: PassedChart; address?: string; cropAddress?: string; load?: (address: string) => Promise<ArrayBuffer>;
}) {
  const { t, visit } = useApp();
  const [open, setOpen] = useState(false);
  const [ready, setReady] = useState<{ visit: typeof visit; index: ChartIndex } | null>(null);
  const [place, setPlace] = useState<ChartPlace | ''>('');
  const [failed, setFailed] = useState(false);
  const [crop, setCrop] = useState<{ visit: typeof visit; url: string } | null>(null);
  useEffect(() => {
    if (!open) return;
    let current = true, objectUrl: string | null = null;
    setReady(null); setFailed(false); setPlace(''); setCrop(null);
    const bytes = (path: string) => load ? load(path) : fetchFile(path).then(answer => answer.data.arrayBuffer());
    const data = chart.document ? Promise.resolve(chartIndex(chart.sha256, chart.document))
      : bytes(address ?? '').then(raw => readChart(raw, chart.sha256, chart.size));
    data.then(index => { if (current && isCurrent(visit)) setReady({ visit, index }); })
      .catch(() => { if (current && isCurrent(visit)) setFailed(true); });
    if (cropAddress) bytes(cropAddress).then(async raw => {
      if (raw.byteLength !== chart.preview_size) throw new Error('chart_damaged');
      const hash = [...new Uint8Array(await crypto.subtle.digest('SHA-256', raw))].map(n => n.toString(16).padStart(2, '0')).join('');
      if (hash !== chart.preview_sha256) throw new Error('chart_damaged');
      if (current && isCurrent(visit)) {
        objectUrl = URL.createObjectURL(new Blob([raw], { type: 'image/png' })); setCrop({ visit, url: objectUrl });
      }
    }).catch(() => { /* The native chart stays readable; an unavailable crop is labelled by the reader. */ });
    return () => { current = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [open, chart.sha256, address, cropAddress, visit]);
  return <section className="pass-reader" data-passed-chart={chart.sha256}>
    <button type="button" className="project-button" aria-expanded={open} onClick={() => setOpen(!open)} data-passed-chart-open>
      {open ? t('passHide') : fill(t('chartPassRead'), { title: chart.title || t('projectChart') })}</button>
    {open && (failed ? <p role="alert">{t('passLoadFailed')}</p> : <ChartReading file={{ title: chart.title, schema: 'stitch-chart-transfer', source: null }}
      index={ready?.visit === visit ? ready.index : undefined} saved={place} onPlace={setPlace} t={t}
      preview={crop?.visit === visit ? crop.url : null} source={null} />)}
    {open && ready?.visit === visit && Object.entries(ready.index.doc.explanations ?? {}).map(([cell, words]) => <p key={cell}>
      {fill(t('chartPassExplain'), { cell })}: {words}</p>)}
  </section>;
}
