import { useEffect, useState } from 'react';
import { fill, formatDate, type Translate } from '../projects/text.ts';
import ChartGrid, { ChartRows } from './ChartGrid.tsx';
import { approvedPreview, downloadApprovedChart, operationName, readApprovedChart, repeatTimes, revisionCharts, swatch, textsById, type ChartDocument, type ChartSummary } from './charts.ts';
import { explain } from './api.ts';

/** The approved charts of one version: read only, exactly as approved. Nothing is counted, kept or changed here. */
export default function ChartView({ recipe, revision, t, language }: { recipe: string; revision: { id: string; number: number }; t: Translate; language: string }) {
  const [items, setItems] = useState<ChartSummary[] | null>(null);
  const [open, setOpen] = useState<{ chart: ChartSummary; doc: ChartDocument } | null>(null);
  const [picture, setPicture] = useState<string | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let current = true;
    revisionCharts(recipe, revision.id).then(answer => { if (current) setItems(answer.items); }, reason => { if (current) setError(explain(reason, t)); });
    return () => { current = false; };
  }, [recipe, revision.id]);

  useEffect(() => {
    if (!open) return;
    let current = true, address = '';
    approvedPreview(recipe, revision.id, open.chart.position).then(({ data }) => {
      address = URL.createObjectURL(data);
      if (current) setPicture(address); else URL.revokeObjectURL(address);
    }, () => undefined);
    return () => { current = false; setPicture(null); if (address) URL.revokeObjectURL(address); };
  }, [open?.chart.position]);

  const show = async (chart: ChartSummary) => {
    setError('');
    try { setOpen({ chart, doc: (await readApprovedChart(recipe, revision.id, chart.position)).document }); } catch (reason) { setError(explain(reason, t)); }
  };

  if (open) {
    const { chart, doc } = open;
    const words = textsById(doc);
    const title = chart.title || fill(t('chartNumbered'), { n: chart.position + 1 });
    return (
      <section className="chart-view" aria-label={title} data-chart-view>
        <h3>{title}</h3>
        <p className="project-hint">
          {chart.schema === 'stitch-chart-transfer' ? t('passReviewedBefore') : fill(t('chartApprovedFrom'), { n: chart.source_number, date: formatDate(chart.approved_at!, language) })}
          {chart.page ? ` · ${fill(t('chartPage'), { n: chart.page })}` : ''}
          {chart.carried && ` · ${t('chartCarried')}`}
          {chart.advisory > 0 && ` · ${fill(t('chartAdvisoryCount'), { n: chart.advisory })}`}
        </p>
        <p className="project-hint">{t(`chartTerms_${doc.review.terminology ?? 'none'}`)} · {t(`chartConstruction_${doc.review.construction ?? 'none'}`)}
          {doc.review.sizes.set.length > 0 && ` · ${doc.review.sizes.set.join(', ')}`}</p>
        <h4>{t('chartLegend')}</h4>
        <ul className="chart-legend">
          {doc.review.legend.map(entry => {
            const first = doc.detection.observed.find(item => item.id === entry.observed[0]);
            return (
              <li key={entry.id}>
                <span className="chart-swatch" style={{ background: swatch(first) ?? 'transparent' }} aria-hidden="true">{first?.kind === 'glyph' ? first.text : ''}</span>
                <strong>{entry.key}</strong>
                <span>{entry.label ? words.get(entry.label) : t(`chartKind_${entry.kind}`)}{doc.review.typed.some(item => item.id === entry.label) && ` (${t('chartTyped')})`}</span>
                {entry.kind === 'symbol' && <span>{fill(t('chartMeans'), { rs: entry.rs ? operationName(entry.rs, doc.review.terminology) : '—', ws: entry.ws ? operationName(entry.ws, doc.review.terminology) : '—' })}</span>}
              </li>
            );
          })}
        </ul>
        <ChartGrid doc={doc} t={t} label={title} />
        {doc.review.repeats.length > 0 && <section aria-label={t('chartRepeats')} data-chart-repeat-summary>
          <h4>{t('chartRepeats')}</h4>
          <ol>{[...doc.review.repeats].sort((a, b) => a.order - b.order).map(item => <li key={item.id}>
            <strong>{item.id}</strong>{' '}
            {fill(t('chartRepeatSaid'), { axis: t(`chartAxis_${item.axis}`), c0: item.columns[0], c1: item.columns[1],
              r0: item.rows[0], r1: item.rows[1], times: repeatTimes(item.times, doc.review.sizes.set, t('chartTimesUnknown')) })}
            {item.within && ` (${fill(t('chartRepeatWithin'), { id: item.within })})`}
            {item.text && <p>{words.get(item.text)}</p>}
          </li>)}</ol>
        </section>}
        {picture && <details className="iw-details"><summary>{t('chartSourceCrop')}</summary><img className="chart-crop" src={picture} alt={t('chartSourceCrop')} /></details>}
        {doc.review.counts.length > 0 && <section aria-label={t('chartStatedCounts')}>
          <h4>{t('chartStatedCounts')}</h4><ul>{doc.review.counts.map(item => <li key={`${item.row}:${item.size}`}>
            {fill(t('chartStatedCountSaid'), { row: item.row, size: item.size || t('chartCountNoSize'), count: item.stitches })}
            <p>{words.get(item.text)}</p>
          </li>)}</ul>
        </section>}
        <details className="iw-details" open={doc.detection.grid.rows <= 40}>
          <summary>{t('chartRowsWritten')}</summary>
          <ChartRows doc={doc} t={t} />
        </details>
        {doc.review.notes && <p>{doc.review.notes}</p>}
        {Object.entries(doc.explanations ?? {}).map(([cell, words]) => <p key={cell}>{fill(t('chartPassExplain'), { cell })}: {words}</p>)}
        <div className="extract-actions">
          <button type="button" className="project-button" onClick={() => void downloadApprovedChart(recipe, revision.id, chart.position).catch(reason => setError(explain(reason, t)))}>
            {t('chartDownload')}</button>
          <button type="button" className="project-button" onClick={() => setOpen(null)}>{t('chartAllOfVersion')}</button>
        </div>
        {error && <p className="project-error" role="alert">{error}</p>}
      </section>
    );
  }

  return (
    <section aria-label={fill(t('chartsOfVersion'), { n: revision.number })}>
      <h3>{fill(t('chartsOfVersion'), { n: revision.number })}</h3>
      {!items && !error && <p role="status">{t('loading')}</p>}
      <ul className="history-list">
        {items?.map(chart => (
          <li key={chart.position}>
            <strong>{chart.title || fill(t('chartNumbered'), { n: chart.position + 1 })}</strong>
            <span>{chart.schema === 'stitch-chart-transfer' ? t('passReviewedBefore') : fill(t('chartApprovedFrom'), { n: chart.source_number, date: formatDate(chart.approved_at!, language) })}{chart.carried && ` · ${t('chartCarried')}`}</span>
            <div><button type="button" className="project-button" data-open-chart onClick={() => void show(chart)}>{t('chartShow')}</button></div>
          </li>
        ))}
      </ul>
      {error && <p className="project-error" role="alert">{error}</p>}
    </section>
  );
}
