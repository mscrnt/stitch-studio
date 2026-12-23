import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import './library.css';
import { ApiError, isOver, listRevisions, newId } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill, formatDate, type Translate } from '../projects/text.ts';
import type { RevisionSummary } from '../projects/types.ts';
import NewProjectDialog from '../projects/NewProjectDialog.tsx';
import ProjectChooser from '../projects/ProjectChooser.tsx';
import { FormDialog } from '../stash/parts.tsx';
import { explain } from './api.ts';
import ChartGrid from './ChartGrid.tsx';
import {
  approveChart, boxValid, cancelChart, CHART_OPEN, chartPreview, chartSources, confirmRows, CONSTRUCTIONS, CRAFTS, deleteChart, downloadChartDraft,
  draftPage, LEGEND_KINDS, listCharts, OPERATIONS, operationName, readChart, reselectChart, sameReview, saveChart, sizesFrom, sourcePage, startChart,
  keyFor, parseRepeatTimes, repeatTimes, swatch, TERMINOLOGIES, toPage, toShown, withBinding, withCell, withColourPair, withRepeat, withoutRepeat, withRow, withTyped,
  type Box, type ChartAnswer, type ChartApproved, type ChartDraft, type ChartReview, type ChartSource, type LegendEntry, type LegendKind, type Observed, type PageAbout,
  type ReadingWay, type Selection, type Times,
} from './charts.ts';

const OWN_ERRORS = new Set(['charts_busy', 'too_many_drafts', 'chart_draft_not_found', 'chart_draft_gone', 'operation_reused', 'draft_approved', 'draft_not_open',
  'not_approvable', 'draft_edit_limit', 'invalid_review', 'draft_too_large', 'source_missing', 'source_changed', 'document_invalid', 'check_timeout',
  'check_memory_limit', 'check_failed', 'source_not_reviewed', 'invalid_selection', 'page_not_found', 'page_unreadable', 'chart_already_there',
  'too_many_charts', 'stale_draft', 'asset_not_found', 'component_source_missing']);
const say = (reason: unknown, t: Translate) =>
  reason instanceof ApiError && OWN_ERRORS.has(reason.code) ? t(`chartError_${reason.code}`) : explain(reason, t);

type Pattern = { id: string; title: string };
type View = { kind: 'list' } | { kind: 'choose'; again?: ChartDraft } | { kind: 'review'; id: string };

/** Reads one region of one page of one file of a saved version into a chart draft (stitch-chart/1), lets its person check
 *  every cell against the source and decide what each colour or symbol means, and approve it into a new version. Online only. */
export default function ChartDialog({ recipe, onClose, onOpenProject }: { recipe: Pattern; onClose: () => void; onOpenProject?: (id: string) => void }) {
  const { t, language } = useApp();
  const [view, setView] = useState<View>({ kind: 'list' });
  const [items, setItems] = useState<ChartDraft[] | null>(null);
  const [more, setMore] = useState<string | null>(null);
  const [days, setDays] = useState(30);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [confirming, setConfirming] = useState('');
  const alive = useRef(true);
  const ops = useRef(new Map<string, string>());
  const opFor = (key: string) => ops.current.get(key) ?? ops.current.set(key, newId()).get(key)!;

  const refresh = useCallback(async () => {
    const listed = await listCharts(recipe.id);
    if (!alive.current) return;
    setItems(listed.items);
    setMore(listed.next);
    setDays(listed.days);
  }, [recipe.id]);

  useEffect(() => {
    alive.current = true;
    refresh().catch(reason => { if (alive.current) setError(say(reason, t)); });
    return () => { alive.current = false; };
  }, [refresh]);

  const waiting = !!items?.some(item => CHART_OPEN.includes(item.status));
  useEffect(() => {
    if (!waiting || view.kind !== 'list') return;
    const timer = setInterval(() => {
      listCharts(recipe.id).then(listed => { if (alive.current) { setItems(listed.items); setMore(listed.next); } },
        reason => { if (isOver(reason)) clearInterval(timer); });
    }, 1000);
    return () => clearInterval(timer);
  }, [waiting, view.kind, recipe.id]);

  const act = async (key: string, work: () => Promise<unknown>) => {
    setBusy(true);
    setError('');
    try {
      await work();
      ops.current.delete(key);
      await refresh();
    } catch (reason) {
      if (alive.current) setError(say(reason, t));
    } finally {
      if (alive.current) setBusy(false);
    }
  };
  const back = () => { setView({ kind: 'list' }); void refresh().catch(() => undefined); };

  if (view.kind === 'choose') return <ChooseRegion recipe={recipe} again={view.again} t={t} onClose={onClose} onBack={back} />;
  if (view.kind === 'review') {
    return <ChartReviewView id={view.id} recipe={recipe} t={t} onClose={onClose} onOpenProject={onOpenProject} onBack={back}
      onChooseAgain={draft => setView({ kind: 'choose', again: draft })} />;
  }

  return (
    <FormDialog title={t('chartTitle')} action={t('chartNew')} t={t} wide busy={busy} error={error} onClose={onClose} onSubmit={() => setView({ kind: 'choose' })}>
      <p className="project-hint">{t('chartIntro')}</p>
      <section aria-labelledby="chart-earlier">
        <h3 id="chart-earlier">{t('chartEarlier')}</h3>
        <p className="project-hint">{fill(t('chartKept'), { days })}</p>
        {!items && !error && <p role="status">{t('loading')}</p>}
        {items?.length === 0 && <p>{t('chartNone')}</p>}
        <ul className="history-list chart-drafts">
          {items?.map(item => (
            <li key={item.id} data-status={item.status}>
              <strong>{fill(t('chartFrom'), { file: item.filename, n: item.revision_number })}{item.selection.page ? ` · ${fill(t('chartPage'), { n: item.selection.page })}` : ''}</strong>
              <span className="project-badge">{t(`chartStatus_${item.status}`)}</span>
              <span>{formatDate(item.created_at, language)}</span>
              {CHART_OPEN.includes(item.status) && <span role="status">{t(`chartStatus_${item.status}`)}</span>}
              {item.failure_code && <span role="alert">{t(`chartFailure_${item.failure_code}`)}</span>}
              {item.version > 0 && <span>{fill(t('chartCounts'), { version: item.version, blocking: item.blocking ?? 0, advisory: item.advisory ?? 0 })}</span>}
              {item.status === 'approved' && item.approved_number !== null && <span>{fill(t('chartApprovedAs'), { n: item.approved_number })}</span>}
              <div className="extract-actions">
                {item.version > 0 && <button type="button" className="project-button" onClick={() => setView({ kind: 'review', id: item.id })}>{t('chartOpen')}</button>}
                {CHART_OPEN.includes(item.status) && !item.cancel_requested &&
                  <button type="button" className="project-button" onClick={() => void act(`cancel:${item.id}`, () => cancelChart(item.id, opFor(`cancel:${item.id}`)))}>{t('chartCancel')}</button>}
                {['failed', 'cancelled', 'interrupted'].includes(item.status) &&
                  <button type="button" className="project-button" onClick={() => setView({ kind: 'choose', again: item })}>{t('chartChooseAgain')}</button>}
                {confirming === item.id
                  ? <button type="button" className="project-button extract-danger" onClick={() => void act(`delete:${item.id}`, async () => {
                    await deleteChart(item.id, opFor(`delete:${item.id}`));
                    setConfirming('');
                  })}>{t('chartDeleteConfirm')}</button>
                  : <button type="button" className="project-button" onClick={() => setConfirming(item.id)}>{t('extractDelete')}</button>}
              </div>
            </li>
          ))}
        </ul>
        {more && <button type="button" className="project-button" onClick={() => void act('more', async () => {
          const listed = await listCharts(recipe.id, more);
          setItems(current => [...(current ?? []), ...listed.items]);
          setMore(listed.next);
        })}>{t('chartMore')}</button>}
      </section>
    </FormDialog>
  );
}

// ── Choosing what to read ────────────────────────────────────────────────────

/** A version, one of its files, a page, and a rectangle around the chart (and, if wanted, around its legend). */
function ChooseRegion({ recipe, again, t, onClose, onBack }: { recipe: Pattern; again?: ChartDraft; t: Translate; onClose: () => void; onBack: () => void }) {
  const { language } = useApp();
  const [revisions, setRevisions] = useState<RevisionSummary[] | null>(null);
  const [revision, setRevision] = useState(again?.revision_id ?? '');
  const [sources, setSources] = useState<{ items: ChartSource[]; charts: number; most_charts: number } | null>(null);
  const [asset, setAsset] = useState(again?.asset_id ?? '');
  const [page, setPage] = useState(again?.selection.page ?? 1);
  const [about, setAbout] = useState<PageAbout | null>(null);
  const [picture, setPicture] = useState<string | null>(null);
  const [region, setRegion] = useState<Box | null>(again?.selection.region ?? null);
  const [legend, setLegend] = useState<Box | null>(again?.selection.legend_region ?? null);
  const [drawing, setDrawing] = useState<'region' | 'legend'>('region');
  const [way, setWay] = useState<ReadingWay>(again?.selection.kind ?? 'auto');
  const [dragged, setDragged] = useState<Box | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const image = useRef<HTMLImageElement>(null);
  const operation = useRef(newId());

  useEffect(() => {
    if (again) return;
    listRevisions(recipe.id).then(answer => {
      setRevisions(answer.revisions);
      setRevision(current => current || answer.current_revision_id || answer.revisions[0]?.id || '');
    }, reason => setError(say(reason, t)));
  }, [recipe.id]);
  useEffect(() => {
    if (!revision || again) return;
    setSources(null);
    chartSources(recipe.id, revision).then(answer => {
      setSources(answer);
      setAsset(current => answer.items.some(item => item.id === current) ? current
        : (answer.items.find(item => item.role !== 'source') ?? answer.items[0])?.id ?? '');
    }, reason => setError(say(reason, t)));
  }, [revision]);
  const file = sources?.items.find(item => item.id === asset);
  const pdf = again ? again.media_type === 'application/pdf' : file?.media_type === 'application/pdf';

  useEffect(() => {
    if (!asset || !revision) return;
    let current = true, address = '';
    setPicture(null);
    (again ? draftPage(again.id, page) : sourcePage(recipe.id, revision, asset, page)).then(({ data, about: told }) => {
      address = URL.createObjectURL(data);
      if (current) { setPicture(address); setAbout(told); } else URL.revokeObjectURL(address);
    }, reason => { if (current) setError(say(reason, t)); });
    return () => { current = false; if (address) URL.revokeObjectURL(address); };
  }, [asset, revision, page]);

  const shown = () => ({ width: image.current?.clientWidth || 1, height: image.current?.clientHeight || 1 });
  const point = (event: React.PointerEvent) => {
    const bounds = image.current!.getBoundingClientRect();
    return [event.clientX - bounds.left, event.clientY - bounds.top] as const;
  };
  const begin = (event: React.PointerEvent) => {
    if (!image.current) return;
    (event.target as Element).setPointerCapture?.(event.pointerId);
    const [x, y] = point(event);
    setDragged([x, y, x, y]);
  };
  const drag = (event: React.PointerEvent) => { if (dragged) { const [x, y] = point(event); setDragged([dragged[0], dragged[1], x, y]); } };
  const end = () => {
    if (!dragged || !about) return;
    const box = toPage(dragged, shown(), about.frame);
    (drawing === 'region' ? setRegion : setLegend)(box);
    setDragged(null);
  };
  const frame: PageAbout['frame'] = about?.frame ?? { width: 1, height: 1, unit: 'pt' };
  const ready = boxValid(region, frame) && (legend === null || boxValid(legend, frame)) && !!asset;

  const submit = async () => {
    if (!ready || !region) return;
    const selection: Selection = { page: pdf ? page : null, region, legend_region: pdf ? legend : null, kind: pdf ? way : (way === 'raster' ? 'raster' : 'auto') };
    setBusy(true);
    setError('');
    try {
      if (again) await reselectChart(again.id, { operation_id: operation.current, base_version: again.version, base_sha256: again.document_sha256, selection });
      else await startChart(recipe.id, { operation_id: operation.current, revision_id: revision, asset_id: asset, selection });
      onBack();
    } catch (reason) {
      setError(say(reason, t));
      setBusy(false);
    }
  };
  const outline = (box: Box | null, kind: string) => {
    if (!box || !picture || !image.current) return null;
    const [x0, y0, x1, y1] = toShown(box, shown(), frame);
    return <div className="chart-box" data-kind={kind} style={{ left: x0, top: y0, width: x1 - x0, height: y1 - y0 }} />;
  };
  const numbers = (box: Box | null, set: (box: Box) => void, name: string) => (
    <fieldset className="chart-numbers">
      <legend>{fill(t('chartBoxNumbers'), { unit: frame.unit, what: name })}</legend>
      {(['x0', 'y0', 'x1', 'y1'] as const).map((label, at) => (
        <label key={label}><span>{label}</span>
          <input type="number" inputMode="decimal" min={0} step="any" value={box?.[at] ?? ''}
            onChange={event => { const next = [...(box ?? [0, 0, 0, 0])] as Box; next[at] = Number(event.target.value); set(next); }} /></label>
      ))}
    </fieldset>
  );

  return (
    <FormDialog title={again ? t('chartChooseAgain') : t('chartNew')} action={t('chartRead')} t={t} wide busy={busy} error={error} onClose={onClose}
      disabled={!ready} why={t('chartWhyRegion')} onSubmit={() => void submit()}
      footer={<button type="button" className="project-button" onClick={onBack} disabled={busy}>{t('back')}</button>}>
      {again ? <p className="project-hint">{fill(t('chartAgainFrom'), { file: again.filename, n: again.revision_number })}{again.version > 0 && ` · ${t('chartAgainOutdated')}`}</p> : <>
        <label className="project-field">
          <span>{t('chartVersion')}</span>
          <select value={revision} onChange={event => setRevision(event.target.value)}>
            {revisions?.map(item => <option key={item.id} value={item.id}>{fill(t('projectVersionSaved'), { n: item.number, date: formatDate(item.captured_at, language) })}</option>)}
          </select>
        </label>
        {sources && <p className="project-hint">{fill(t('chartHowMany'), { n: sources.charts, most: sources.most_charts })}</p>}
        {sources?.items.length === 0 && <p role="alert">{t('chartNoSources')}</p>}
        <label className="project-field">
          <span>{t('chartFile')}</span>
          <select value={asset} onChange={event => { setAsset(event.target.value); setPage(1); setRegion(null); setLegend(null); }}>
            {sources?.items.map(item => <option key={item.id} value={item.id}>{item.filename}{item.role === 'source' ? ` (${t('chartOriginalFile')})` : ''}</option>)}
          </select>
        </label>
      </>}
      {pdf && (
        <label className="project-field">
          <span>{fill(t('chartPageOf'), { total: about?.pages ?? '…' })}</span>
          <input type="number" min={1} max={about?.pages ?? 500} value={page} onChange={event => { setPage(Math.max(1, Number(event.target.value) || 1)); setRegion(null); setLegend(null); }} />
        </label>
      )}
      <fieldset className="extract-order">
        <legend>{t('chartDrawWhat')}</legend>
        <label><input type="radio" name="chart-draw" checked={drawing === 'region'} onChange={() => setDrawing('region')} /> {t('chartDrawRegion')}</label>
        {pdf && <label><input type="radio" name="chart-draw" checked={drawing === 'legend'} onChange={() => setDrawing('legend')} /> {t('chartDrawLegend')}</label>}
        {legend && <button type="button" className="project-button" onClick={() => setLegend(null)}>{t('chartNoLegendRegion')}</button>}
      </fieldset>
      <p className="project-hint">{t('chartDrawHint')}</p>
      <div className="chart-page" onPointerDown={begin} onPointerMove={drag} onPointerUp={end} onPointerCancel={() => setDragged(null)}>
        {picture ? <img ref={image} src={picture} alt={pdf ? fill(t('chartPage'), { n: page }) : t('chartPicture')} draggable={false} /> : <p role="status">{t('loading')}</p>}
        {outline(region, 'region')}
        {outline(legend, 'legend')}
        {dragged && <div className="chart-box" data-kind="drawing" style={{ left: Math.min(dragged[0], dragged[2]), top: Math.min(dragged[1], dragged[3]),
          width: Math.abs(dragged[2] - dragged[0]), height: Math.abs(dragged[3] - dragged[1]) }} />}
      </div>
      {numbers(region, setRegion, t('chartDrawRegion'))}
      {pdf && legend && numbers(legend, setLegend, t('chartDrawLegend'))}
      <label className="project-field">
        <span>{t('chartWay')}</span>
        <select value={way} onChange={event => setWay(event.target.value as ReadingWay)}>
          {(pdf ? ['auto', 'vector', 'glyph', 'raster'] as const : ['auto', 'raster'] as const).map(value => <option key={value} value={value}>{t(`chartWay_${value}`)}</option>)}
        </select>
        <small>{t('chartWayHint')}</small>
      </label>
    </FormDialog>
  );
}

// ── Reviewing one draft ──────────────────────────────────────────────────────

function ChartReviewView({ id, recipe, t, onBack, onClose, onOpenProject, onChooseAgain }: {
  id: string; recipe: Pattern; t: Translate; onBack: () => void; onClose: () => void; onOpenProject?: (id: string) => void; onChooseAgain: (draft: ChartDraft) => void;
}) {
  const [answer, setAnswer] = useState<ChartAnswer | null>(null);
  const [review, setReview] = useState<ChartReview | null>(null);
  const [crop, setCrop] = useState<string | null>(null);
  const [cell, setCell] = useState<[number, number] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [conflict, setConflict] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const [compared, setCompared] = useState(false);
  const [approved, setApproved] = useState<ChartApproved | null>(null);
  const [starting, setStarting] = useState(false);
  const [choosing, setChoosing] = useState(false);   // Add to project, with this approved version (ST-160)
  const alive = useRef(true);
  const ops = useRef(new Map<string, string>());
  const opFor = (key: string) => ops.current.get(key) ?? ops.current.set(key, newId()).get(key)!;

  const load = useCallback(async () => {
    const read = await readChart(id);
    if (!alive.current) return;
    setAnswer(read);
    setReview(read.document.review);
    setConflict(false);
  }, [id]);
  useEffect(() => {
    alive.current = true;
    load().catch(reason => { if (alive.current) setError(say(reason, t)); });
    return () => { alive.current = false; };
  }, [load]);
  useEffect(() => {
    if (!answer) return;
    let current = true, address = '';
    chartPreview(id, answer.version).then(({ data }) => {
      address = URL.createObjectURL(data);
      if (current) setCrop(address); else URL.revokeObjectURL(address);
    }, () => undefined);
    return () => { current = false; if (address) URL.revokeObjectURL(address); };
  }, [id, answer?.version]);

  const doc = answer?.document;
  const draft = answer?.draft;
  const marked = useMemo(() => new Set(doc?.diagnostics.filter(item => item.severity === 'blocking').flatMap(item => item.cells.map(([r, c]) => `${r}:${c}`)) ?? []), [doc]);
  const dirty = !!doc && !!review && !sameReview(review, doc.review);

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError('');
    try { await work(); } catch (reason) {
      if (!alive.current) return;
      if (reason instanceof ApiError && reason.code === 'stale_draft') setConflict(true); else setError(say(reason, t));
    } finally { if (alive.current) setBusy(false); }
  };
  const save = () => run(async () => {
    if (!answer || !review) return;
    const key = `save:${answer.version}:${JSON.stringify(review)}`;
    await saveChart(id, { operation_id: opFor(key), base_version: answer.version, base_sha256: answer.document_sha256, review });
    ops.current.delete(key);
    await load();
  });
  const approve = () => run(async () => {
    if (!answer || !draft) return;
    const key = `approve:${answer.version}`;
    const made = await approveChart(id, { operation_id: opFor(key), version: answer.version, document_sha256: answer.document_sha256,
      source_revision_id: draft.revision_id, file_sha256: draft.file_sha256, source_reviewed: true });
    ops.current.delete(key);
    if (alive.current) setApproved(made);
  });

  const back = <button type="button" className="project-button" onClick={onBack} disabled={busy}>{t('back')}</button>;

  if (approved) {
    return <>
      <FormDialog title={t('chartTitle')} t={t} wide onClose={onClose} footer={back}>
        <p className="project-note" role="status">{fill(t('chartApprovedDone'), { n: approved.revision.number })}</p>
        <p className="project-hint">{t('chartApprovedProjects')}</p>
        <button type="button" className="project-button project-button--main" data-chart-add-project onClick={() => setChoosing(true)}>{t('projectAddTitle')}</button>
      </FormDialog>
      {choosing && <ProjectChooser pattern={recipe} revision={approved.revision.id} onClose={() => setChoosing(false)}
        onOpen={id => { setChoosing(false); onClose(); onOpenProject?.(id); }} onNew={() => { setChoosing(false); setStarting(true); }} />}
      {starting && <NewProjectDialog pattern={recipe} revision={approved.revision.id} onClose={() => setStarting(false)}
        onCreated={project => { setStarting(false); onClose(); onOpenProject?.(project.id); }} />}
    </>;
  }
  if (!doc || !draft || !review || !answer) {
    return <FormDialog title={t('chartTitle')} t={t} wide error={error} onClose={onClose} footer={back}><p role="status">{t('loading')}</p></FormDialog>;
  }

  const blocking = doc.diagnostics.filter(item => item.severity === 'blocking');
  const advisory = doc.diagnostics.filter(item => item.severity === 'advisory');
  const isOpen = draft.status === 'open';
  const approvable = isOpen && !dirty && doc.summary.approvable && answer.version === draft.version;
  const why = !isOpen ? t(`chartStatus_${draft.status}`) : dirty ? t('chartWhySave') : !doc.summary.approvable ? t('chartWhyBlocking') : '';

  if (previewing && approvable) {
    return (
      <FormDialog title={t('chartApproveTitle')} action={t('chartApprove')} t={t} wide busy={busy} error={error} onClose={onClose}
        disabled={!compared} why={t('chartWhyCompare')} onSubmit={() => void approve()}
        footer={<button type="button" className="project-button" onClick={() => setPreviewing(false)} disabled={busy}>{t('back')}</button>}>
        <p>{fill(t('chartApproveWhat'), { version: answer.version, source: draft.revision_number, file: draft.filename })}</p>
        <ul className="native-facts">
          <li>{t('chartApproveFiles')}</li>
          <li>{t('chartApproveProjects')}</li>
          <li>{t('chartApproveNotCounted')}</li>
        </ul>
        {advisory.length > 0 && <details className="iw-details" data-chart-final-notes>
          <summary>{fill(t('nativeAdvisory'), { n: advisory.length })}</summary>
          <Problems items={advisory} t={t} />
        </details>}
        <details className="iw-details"><summary>{t('details')}</summary>
          <p className="project-hint">{fill(t('chartBinds'), { sha: answer.document_sha256.slice(0, 12), file: draft.file_sha256.slice(0, 12) })}</p>
        </details>
        <label className="project-check"><input type="checkbox" checked={compared} onChange={event => setCompared(event.target.checked)} /> {t('chartCompared')}</label>
      </FormDialog>
    );
  }

  const change = (next: ChartReview) => { if (isOpen) setReview(next); };
  const blankKey = review.legend.some(entry => !entry.key.trim());
  const gridRef = blocking.find(item => item.code === 'grid_unconfirmed')?.ref ?? null;
  const pairs = doc.diagnostics.filter(item => item.code === 'colour_ambiguous' && item.ref).map(item => item.ref!.split('~') as [string, string]);

  return (
    <FormDialog title={t('chartTitle')} action={t('chartSave')} t={t} wide busy={busy} dirty={dirty} error={error} onClose={onClose}
      disabled={!dirty || !isOpen || blankKey} why={!isOpen ? t(`chartStatus_${draft.status}`) : blankKey ? t('chartWhyKey') : t('chartWhyNothing')} onSubmit={() => void save()}
      footer={<>
        {back}
        <button type="button" className="project-button" onClick={() => void downloadChartDraft(id, answer.version).catch(reason => setError(say(reason, t)))}>{t('chartDownloadDraft')}</button>
        {isOpen && <button type="button" className="project-button" disabled={dirty} onClick={() => onChooseAgain(draft)}>{t('chartChooseAgain')}</button>}
        {isOpen && <button type="button" className="project-button" disabled={!approvable} aria-describedby="chart-why-approve" onClick={() => setPreviewing(true)}>{t('chartReviewApproval')}</button>}
      </>}>
      {draft.status === 'approved' && draft.approved_number !== null
        ? <p className="project-note" data-approved>{fill(t('chartApprovedAs'), { n: draft.approved_number })}</p>
        : <p className="extract-label">{t('chartNotApproved')}</p>}
      <p className="project-hint" id="chart-why-approve" role="status">
        {fill(t('chartCounts'), { version: answer.version, blocking: blocking.length, advisory: advisory.length })}{why && ` · ${why}`}
      </p>
      {conflict && (
        <div className="project-note native-conflict" role="alert">
          <p>{t('chartConflict')}</p>
          <button type="button" className="project-button" onClick={() => void run(load)}>{t('chartConflictReload')}</button>
        </div>
      )}
      <section aria-labelledby="chart-problems">
        <h3 id="chart-problems">{fill(t('nativeBlocking'), { n: blocking.length })}</h3>
        {blocking.length === 0 ? <p className="project-hint">{t('nativeNoBlocking')}</p>
          : blocking.length>5 ? <details className="iw-details" data-chart-review-checks>
            <summary>{fill(t('nativeAllChecks'),{n:blocking.length})}</summary>
            <Problems items={blocking} t={t} onPick={setCell} />
          </details> : <Problems items={blocking} t={t} onPick={setCell} />}
        {gridRef && isOpen && <button type="button" className="project-button" onClick={() => change({ ...review, grid: gridRef })} data-confirm-grid>
          {fill(t('chartConfirmGrid'), { columns: doc.detection.grid.columns, rows: doc.detection.grid.rows })}</button>}
        {advisory.length > 0 && <details className="iw-details"><summary>{fill(t('nativeAdvisory'), { n: advisory.length })}</summary><Problems items={advisory} t={t} onPick={setCell} /></details>}
      </section>
      <div className="extract-compare chart-compare">
        <figure className="extract-original chart-source">
          <figcaption>{t('chartSourceCrop')}</figcaption>
          {crop ? <img src={crop} alt={t('chartSourceCrop')} /> : <p role="status">{t('loading')}</p>}
        </figure>
        <div className="chart-read">
          <h4>{t('chartWhatWasRead')}</h4>
          <ChartGrid doc={{ ...doc, review }} t={t} marked={marked} selected={cell} onSelect={setCell} label={t('chartWhatWasRead')} />
        </div>
      </div>
      {cell && <CellPanel key={cell.join(':')} doc={doc} review={review} cell={cell} t={t} open={isOpen} onChange={change} />}
      <Settings review={review} t={t} open={isOpen} onChange={change} />
      <Legend doc={doc} review={review} t={t} open={isOpen} onChange={change} />
      {pairs.length > 0 && (
        <section aria-labelledby="chart-pairs">
          <h3 id="chart-pairs">{t('chartPairs')}</h3>
          <ul className="history-list">
            {pairs.map(pair => {
              const [a, b] = pair.map(value => doc.detection.observed.find(item => item.id === value));
              return (
                <li key={pair.join('~')}>
                  <span className="chart-swatch" style={{ background: swatch(a) ?? '' }} aria-hidden="true" /><span className="chart-swatch" style={{ background: swatch(b) ?? '' }} aria-hidden="true" />
                  <span>{fill(t('chartPairCells'), { a: a?.cells ?? 0, b: b?.cells ?? 0 })}</span>
                  {isOpen && <div className="extract-actions">
                    <button type="button" className="project-button" onClick={() => change(withColourPair(review, pair, 'distinct'))}>{t('chartPairDistinct')}</button>
                    <button type="button" className="project-button" onClick={() => change(withColourPair(review, pair, 'merge'))}>{t('chartPairMerge')}</button>
                  </div>}
                </li>
              );
            })}
          </ul>
        </section>
      )}
      <Rows doc={doc} review={review} t={t} open={isOpen} onChange={change} />
      <Repeats doc={doc} review={review} t={t} open={isOpen} onChange={change} />
      <StatedCounts doc={doc} review={review} t={t} open={isOpen} onChange={change} />
    </FormDialog>
  );
}

function Problems({ items, t, onPick }: { items: ChartAnswer['document']['diagnostics']; t: Translate; onPick?: (cell: [number, number]) => void }) {
  return (
    <ul className="native-problems">
      {items.map(item => {
        const text = fill(t(`chartCode_${item.code}`), { n: item.count });
        return (
          <li key={`${item.code}:${item.ref ?? ''}`} data-code={item.code} data-severity={item.severity}>
            {item.cells[0] && onPick ? <button type="button" className="native-link" onClick={() => onPick(item.cells[0]!)}>{text}</button> : <span>{text}</span>}
          </li>
        );
      })}
    </ul>
  );
}

type Part = { review: ChartReview; t: Translate; open: boolean; onChange: (review: ChartReview) => void };
type DocPart = Part & { doc: ChartAnswer['document'] };

/** One cell: what was read there, and a correction with its reason. */
function CellPanel({ doc, review, cell, t, open, onChange }: DocPart & { cell: [number, number] }) {
  const [row, column] = cell;
  const read = doc.detection.cells[row - 1]?.[column - 1];
  const existing = review.cells.find(item => item.row === row && item.column === column);
  const [to, setTo] = useState(existing?.observed ?? '');
  const [note, setNote] = useState(existing?.note ?? '');
  const choices = doc.detection.observed.filter(item => ['fill', 'glyph', 'empty'].includes(item.kind));
  const name = (item: Observed | undefined) => item ? (item.text ?? t(`chartObserved_${item.kind}`)) + (item.rgb ? ` ${item.rgb.join(',')}` : '') : '';
  return (
    <section className="native-decide" aria-labelledby="chart-cell">
      <h3 id="chart-cell">{fill(t('chartCell'), { row, column })}</h3>
      <p>{fill(t('chartCellRead'), { what: name(doc.detection.observed.find(item => item.id === read)) })}</p>
      {open && <div className="native-form">
        <label className="project-field"><span>{t('chartCellTo')}</span>
          <select value={to} onChange={event => setTo(event.target.value)}>
            <option value="">{t('nativeChoose')}</option>
            {choices.map(item => <option key={item.id} value={item.id}>{name(item)}</option>)}
          </select></label>
        <label className="project-field"><span>{t('nativeReasonWhy')}</span><input value={note} maxLength={500} onChange={event => setNote(event.target.value)} /></label>
        <button type="button" className="project-button" disabled={!to || !note.trim()} onClick={() => onChange(withCell(review, row, column, { observed: to, note }))}>{t('nativeCorrect')}</button>
        {existing && <button type="button" className="project-button" onClick={() => onChange(withCell(review, row, column, null))}>{t('nativeRemove')}</button>}
      </div>}
    </section>
  );
}

/** What the whole chart is: its title, how it is made, its craft and terms, its sizes and notes. Nothing is preset. */
function Settings({ review, t, open, onChange }: Part) {
  const [sizes, setSizes] = useState(review.sizes.set.join(', '));
  return (
    <section aria-labelledby="chart-settings" className="chart-settings">
      <h3 id="chart-settings">{t('chartAbout')}</h3>
      <label className="project-field"><span>{t('chartName')}</span>
        <input value={review.title} maxLength={120} disabled={!open} onChange={event => onChange({ ...review, title: event.target.value })} /></label>
      <fieldset className="extract-order" disabled={!open}>
        <legend>{t('chartConstruction')}</legend>
        {CONSTRUCTIONS.map(value => <label key={value}><input type="radio" name="chart-construction" checked={review.construction === value}
          onChange={() => onChange({ ...review, construction: value })} /> {t(`chartConstruction_${value}`)}</label>)}
      </fieldset>
      <label className="project-field"><span>{t('nativeCraft')}</span>
        <select value={review.craft ?? ''} disabled={!open} onChange={event => onChange({ ...review, craft: (event.target.value || null) as ChartReview['craft'] })}>
          <option value="">{t('nativeChoose')}</option>
          {CRAFTS.map(value => <option key={value} value={value}>{t(`chartCraft_${value}`)}</option>)}
        </select></label>
      <label className="project-field"><span>{t('chartTerms')}</span>
        <select value={review.terminology ?? ''} disabled={!open} onChange={event => onChange({ ...review, terminology: (event.target.value || null) as ChartReview['terminology'] })}>
          <option value="">{t('nativeChoose')}</option>
          {TERMINOLOGIES.map(value => <option key={value} value={value}>{t(`chartTerms_${value}`)}</option>)}
        </select>
        <small>{t('chartTermsHint')}</small></label>
      <label className="project-field"><span>{t('chartSizes')}</span>
        <input value={sizes} disabled={!open} onChange={event => setSizes(event.target.value)}
          onBlur={() => onChange({ ...review, sizes: { set: sizesFrom(sizes), applies: 'all' } })} />
        <small>{t('chartSizesHint')}</small></label>
      <label className="project-field"><span>{t('nativeNote')}</span>
        <textarea value={review.notes} maxLength={500} rows={2} disabled={!open} onChange={event => onChange({ ...review, notes: event.target.value })} /></label>
    </section>
  );
}

/** Each colour or symbol that was read, and what the person says it means, with the legend words it is from. */
function Legend({ doc, review, t, open, onChange }: DocPart) {
  const texts = [...doc.detection.texts, ...review.typed];
  const typedAllowed = !doc.detection.source.text_layer;
  const [typing, setTyping] = useState<Record<string, string>>({});
  const operations = review.craft === 'knitting' || review.craft === 'crochet' ? OPERATIONS[review.craft] : [];
  return (
    <section aria-labelledby="chart-legend">
      <h3 id="chart-legend">{t('chartLegend')}</h3>
      <p className="project-hint">{t(typedAllowed ? 'chartLegendTypedHint' : 'chartLegendHint')}</p>
      <ul className="chart-bindings">
        {doc.detection.observed.map((item, index) => {
          const bound = review.legend.find(entry => entry.observed.includes(item.id));
          const kinds = (Object.keys(LEGEND_KINDS) as LegendKind[]).filter(kind => LEGEND_KINDS[kind].includes(item.kind));
          const set = (patch: Partial<Omit<LegendEntry, 'id' | 'observed'>>) => {
            const { kind, label, key, rs, ws } = { ...(bound ?? { kind: kinds[0]!, label: null, key: keyFor(item, index), rs: null, ws: null }), ...patch };
            onChange(withBinding(review, item.id, { kind, label, key, rs, ws }));
          };
          return (
            <li key={item.id} data-observed={item.id} data-kind={item.kind}>
              <span className="chart-swatch" style={{ background: swatch(item) ?? 'transparent' }} aria-hidden="true">{item.kind === 'glyph' ? item.text : ''}</span>
              <span>{fill(t('chartObservedCells'), { what: item.text ?? t(`chartObserved_${item.kind}`), n: item.cells })}</span>
              {kinds.length === 0 ? <span role="note">{t(`chartUnsupported_${item.kind}`)}</span> : <>
                <select aria-label={t('chartMeaning')} value={bound?.kind ?? ''} disabled={!open}
                  onChange={event => event.target.value ? set({ kind: event.target.value as LegendKind }) : onChange(withBinding(review, item.id, null))}>
                  <option value="">{t('chartUnbound')}</option>
                  {kinds.map(kind => <option key={kind} value={kind}>{t(`chartKind_${kind}`)}</option>)}
                </select>
                {bound && <>
                  <label className="chart-inline"><span>{t('chartKey')}</span>
                    <input value={bound.key} maxLength={8} disabled={!open} onChange={event => set({ key: event.target.value })} /></label>
                  {bound.kind !== 'absent' && <select aria-label={t('chartLabel')} value={bound.label ?? ''} disabled={!open} onChange={event => set({ label: event.target.value || null })}>
                    <option value="">{t('chartNoLabel')}</option>
                    {texts.map(text => <option key={text.id} value={text.id}>{text.text}{text.id.startsWith('y') ? ` (${t('chartTyped')})` : ''}</option>)}
                  </select>}
                  {typedAllowed && open && bound.kind !== 'absent' && <span className="chart-inline">
                    <input aria-label={t('chartTypeLabel')} placeholder={t('chartTypeLabel')} maxLength={200} value={typing[item.id] ?? ''}
                      onChange={event => setTyping({ ...typing, [item.id]: event.target.value })} />
                    <button type="button" className="project-button" disabled={!typing[item.id]?.trim()} onClick={() => {
                      const [next, label] = withTyped(review, typing[item.id] ?? '', doc.detection.source.region);
                      onChange(withBinding(next, item.id, { kind: bound.kind, label, key: bound.key, rs: bound.rs, ws: bound.ws }));
                      setTyping({ ...typing, [item.id]: '' });
                    }}>{t('chartUseTyped')}</button></span>}
                  {bound.kind === 'symbol' && (['rs', 'ws'] as const).map(side => (
                    <select key={side} aria-label={t(`chartOn_${side}`)} value={bound[side] ?? ''} disabled={!open || !operations.length} onChange={event => set({ [side]: event.target.value || null })}>
                      <option value="">{t(`chartOn_${side}`)}: {t('nativeChoose')}</option>
                      {operations.map(op => <option key={op} value={op}>{t(`chartOn_${side}`)}: {operationName(op, review.terminology)}</option>)}
                    </select>
                  ))}
                </>}
              </>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Which way each row is worked. Confirming all rows at once uses the choices said; each row can then be changed. */
function Rows({ doc, review, t, open, onChange }: DocPart) {
  const [first, setFirst] = useState<'rs' | 'ws'>('rs');
  const rows = doc.detection.grid.rows;
  return (
    <section aria-labelledby="chart-rows">
      <h3 id="chart-rows">{fill(t('chartRowsConfirmed'), { n: review.rows.length, total: rows })}</h3>
      {open && <div className="native-form">
        <label className="project-field"><span>{t('chartFirstSide')}</span>
          <select value={first} onChange={event => setFirst(event.target.value as 'rs' | 'ws')}>
            <option value="rs">{t('chartSide_rs')}</option><option value="ws">{t('chartSide_ws')}</option>
          </select></label>
        <button type="button" className="project-button" disabled={!review.construction} onClick={() => onChange(confirmRows(review, rows, first, review.construction!))}>
          {t('chartConfirmRows')}</button>
        {!review.construction && <small>{t('chartRowsNeedConstruction')}</small>}
      </div>}
      {review.rows.length > 0 && <details className="iw-details"><summary>{t('chartEachRow')}</summary>
        <ol className="chart-row-list">
          {review.rows.map(entry => (
            <li key={entry.row}>
              <label className="chart-inline"><span>{t('chartPrintedNumber')}</span>
                <input type="number" min={0} max={100000} value={entry.printed ?? ''} disabled={!open}
                  onChange={event => onChange(withRow(review, { ...entry, printed: event.target.value === '' ? null : Number(event.target.value) }))} /></label>
              <select aria-label={t('chartSide')} value={entry.side} disabled={!open} onChange={event => onChange(withRow(review, { ...entry, side: event.target.value as 'rs' | 'ws' }))}>
                <option value="rs">{t('chartSide_rs')}</option><option value="ws">{t('chartSide_ws')}</option></select>
              <select aria-label={t('chartDirection')} value={entry.direction} disabled={!open} onChange={event => onChange(withRow(review, { ...entry, direction: event.target.value as typeof entry.direction }))}>
                <option value="right_to_left">{t('chartDirection_right_to_left')}</option><option value="left_to_right">{t('chartDirection_left_to_right')}</option></select>
            </li>
          ))}
        </ol>
      </details>}
    </section>
  );
}

/** Repeats: where they are, along which axis, how many times (per size, or unknown), and inside which other one. */
function Repeats({ doc, review, t, open, onChange }: DocPart) {
  const { columns, rows } = doc.detection.grid;
  const [axis, setAxis] = useState<'horizontal' | 'vertical'>('horizontal');
  const [span, setSpan] = useState<[number, number, number, number]>([1, columns, 1, rows]);
  const [times, setTimes] = useState('');
  const [within, setWithin] = useState('');
  const [sourceText, setSourceText] = useState('');
  const sizes = review.sizes.set;
  const counted = parseRepeatTimes(times, sizes);
  const needsSource = counted && ('count' in counted ? counted.count === 0 : 'per_size' in counted && counted.per_size.includes(0));
  const ok = counted && (!needsSource || sourceText) && span[0] <= span[1] && span[2] <= span[3] && span[1] <= columns && span[3] <= rows && span.every(v => v >= 1);
  const timesText = (value: Times) => repeatTimes(value, review.sizes.set, t('chartTimesUnknown'));
  return (
    <section aria-labelledby="chart-repeats">
      <h3 id="chart-repeats">{t('chartRepeats')}</h3>
      <ul className="history-list">
        {review.repeats.map(item => (
          <li key={item.id}>
            <strong>{fill(t('chartRepeatSaid'), { axis: t(`chartAxis_${item.axis}`), c0: item.columns[0], c1: item.columns[1], r0: item.rows[0], r1: item.rows[1], times: timesText(item.times) })}</strong>
            {item.within && <span>{fill(t('chartRepeatWithin'), { id: item.within })}</span>}
            {open && <div><button type="button" className="project-button" onClick={() => onChange(withoutRepeat(review, item.id))}>{t('nativeRemove')}</button></div>}
          </li>
        ))}
      </ul>
      {open && <div className="native-form chart-repeat-form">
        <label className="project-field"><span>{t('chartAxis')}</span>
          <select value={axis} onChange={event => { const next = event.target.value as 'horizontal' | 'vertical'; setAxis(next); if (next === 'vertical') setSpan([1, columns, span[2], span[3]]); }}>
            <option value="horizontal">{t('chartAxis_horizontal')}</option><option value="vertical">{t('chartAxis_vertical')}</option></select></label>
        {(['chartColumnsFrom', 'chartColumnsTo', 'chartRowsFrom', 'chartRowsTo'] as const).map((label, at) => (
          <label key={label} className="chart-inline"><span>{t(label)}</span>
            <input type="number" min={1} max={at < 2 ? columns : rows} value={span[at]} disabled={axis === 'vertical' && at < 2}
              onChange={event => { const next = [...span] as typeof span; next[at] = Number(event.target.value); setSpan(next); }} /></label>
        ))}
        <label className="project-field"><span>{t('chartTimes')}</span>
          <input value={times} onChange={event => setTimes(event.target.value)} placeholder={sizes.length > 1 ? sizes.map(() => '1').join(', ') : '2'} />
          <small>{sizes.length > 1 ? fill(t('chartTimesPerSize'), { sizes: sizes.join(', ') }) : t('chartTimesHint')}</small></label>
        <label className="project-field"><span>{t('chartWithin')}</span>
          <select value={within} onChange={event => setWithin(event.target.value)}>
            <option value="">{t('chartWithinNone')}</option>
            {review.repeats.filter(item => !item.within).map(item => <option key={item.id} value={item.id}>{item.id}</option>)}
          </select></label>
        <label className="project-field"><span>{t('chartSourceWords')}</span>
          <select value={sourceText} onChange={event => setSourceText(event.target.value)}>
            <option value="">{t('nativeChoose')}</option>
            {[...doc.detection.texts, ...review.typed].map(item => <option key={item.id} value={item.id}>{item.text}</option>)}
          </select>
          {needsSource && !sourceText && <small>{t('chartZeroSource')}</small>}
        </label>
        <button type="button" className="project-button" disabled={!ok} onClick={() => {
          onChange(withRepeat(review, { axis, columns: [span[0], span[1]], rows: [span[2], span[3]], times: counted!, within: within || null, text: sourceText || null }));
          setTimes('');
        }}>{t('chartAddRepeat')}</button>
      </div>}
    </section>
  );
}

/** Only counts the person can point to in the source, compared by the server on save. */
function StatedCounts({ doc, review, t, open, onChange }: DocPart) {
  const [row, setRow] = useState(1), [size, setSize] = useState('');
  const [stitches, setStitches] = useState(''), [text, setText] = useState('');
  const words = [...doc.detection.texts, ...review.typed];
  const count = Number(stitches);
  const ok = stitches !== '' && Number.isInteger(count) && count >= 0 && count <= 1_000_000 && text
    && review.counts.length < 400 && !review.counts.some(item => item.row === row && item.size === (size || null));
  return <section aria-label={t('chartStatedCounts')} data-chart-stated-counts>
    <h3>{t('chartStatedCounts')}</h3><p className="project-hint">{t('chartStatedCountsHint')}</p>
    <ul className="history-list">{review.counts.map(item => <li key={`${item.row}:${item.size}`}>
      <span>{fill(t('chartStatedCountSaid'), { row: item.row, size: item.size || t('chartCountNoSize'), count: item.stitches })}</span>
      <span>{words.find(word => word.id === item.text)?.text}</span>
      {open && <button type="button" className="project-button" onClick={() => onChange({ ...review, counts: review.counts.filter(value => value !== item) })}>{t('nativeRemove')}</button>}
    </li>)}</ul>
    {open && <div className="native-form">
      <label className="project-field"><span>{t('chartRowDrawnLabel')}</span><select value={row} onChange={event => setRow(Number(event.target.value))}>
        {Array.from({ length: doc.detection.grid.rows }, (_, index) => <option key={index} value={index + 1}>{index + 1}</option>)}
      </select></label>
      <label className="project-field"><span>{t('chartSizes')}</span><select value={size} onChange={event => setSize(event.target.value)}>
        <option value="">{t('chartCountNoSize')}</option>{review.sizes.set.map(label => <option key={label} value={label}>{label}</option>)}
      </select></label>
      <label className="project-field"><span>{t('chartStitches')}</span><input type="number" min={0} max={1000000} value={stitches} onChange={event => setStitches(event.target.value)} /></label>
      <label className="project-field"><span>{t('chartSourceWords')}</span><select value={text} onChange={event => setText(event.target.value)}>
        <option value="">{t('nativeChoose')}</option>{words.map(item => <option key={item.id} value={item.id}>{item.text}</option>)}
      </select></label>
      <button type="button" className="project-button" disabled={!ok} onClick={() => {
        onChange({ ...review, counts: [...review.counts, { row, size: size || null, stitches: count, text }] }); setStitches('');
      }}>{t('chartAddCount')}</button>
    </div>}
  </section>;
}
