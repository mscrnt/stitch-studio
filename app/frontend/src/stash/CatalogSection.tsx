/**
 * For administrators: the shared product catalog. Suggestions are reviewed against the approved revision they change;
 * approving publishes exactly the round that was looked at. Products can stop being suggested (archived) and come back.
 * Imports read an uploaded CSV file only after the administrator mapped its columns and units, and publish only what the
 * preview showed, once confirmed. Who suggested something is never shown here.
 */
import { useCallback, useEffect, useRef, useState, type ChangeEvent } from 'react';
import { Archive, ArchiveRestore, ChevronLeft, ChevronRight, FileUp, TriangleAlert, Trash2 } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { ApiError } from '../projects/api.ts';
import { fill, formatDate } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import {
  FACTS, FACT_LABELS, MEASURE_FACTS, confirmImport, decide, detail, differences, discardImport, entries, entry, explain, factText, importOne, importRows,
  imports, isUnsure, offer, operations, previewImport, queue, uploadImport, type Described, type Entry, type Fact, type Import, type ImportRow, type Imports,
  type Relation, type Reviewed,
} from './catalog.ts';
import { Field, FormDialog } from './parts.tsx';
import { catalogColumnSetup, catalogCsvTemplate } from './catalogFacts.ts';
import '../publishing/publishing.css';

type Tab = 'review' | 'products' | 'import';

/** Two descriptions side by side, the facts that differ marked. */
function Compare({ before, after, proposed }: { before?: Partial<Described> | null; after: Partial<Described>; proposed?: string }) {
  const { t } = useApp();
  const changed = new Set(differences(before ?? null, after));
  return (
    <table className="catalog-compare">
      <thead><tr><th scope="col">{t('catalogFact')}</th>{before !== undefined && <th scope="col">{t('catalogNow')}</th>}<th scope="col">{proposed ?? t('catalogProposed')}</th></tr></thead>
      <tbody>
        <tr><th scope="row">{t('stashBarcode')}</th>{before !== undefined && <td>{before?.barcode ?? ''}</td>}<td>{after.barcode}</td></tr>
        {FACTS.filter(key => after[key] || before?.[key]).map(key => (
          <tr key={key} data-differs={changed.has(key) || undefined}>
            <th scope="row">{t(FACT_LABELS[key])}</th>
            {before !== undefined && <td>{factText(key, before?.[key], t)}</td>}
            <td>{factText(key, after[key], t)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Review({ id, onDecided, onClose }: { id: string; onDecided: () => void; onClose: () => void }) {
  const { t } = useApp();
  const { online } = useStatus();
  const [found, setFound] = useState<Reviewed | null>(null);
  const [feedback, setFeedback] = useState('');
  const [busy, setBusy] = useState(false);
  const [unsure, setUnsure] = useState('');
  const [error, setError] = useState('');
  const ops = useRef(operations()).current;
  useEffect(() => { if (online && !found) detail(id).then(setFound, problem => setError(explain(problem, t, 'stashLoadFailed'))); }, [online, found, id]);

  const act = async (action: 'approve' | 'reject') => {
    if (!found) return;
    const key = `${action}:${found.version}:${found.round}`;
    setBusy(true);
    setError('');
    try {
      setFound(await decide(found.id, ops.of(key), { version: found.version, round: found.round, expect_revision: found.current_revision ?? 0, action, feedback: feedback.trim() }));
      ops.done(key);
      setUnsure('');
      onDecided();
    } catch (problem) {
      const unknown = isUnsure(problem);
      if (!unknown) ops.done(key);
      setUnsure(unknown ? action : '');
      if (problem instanceof ApiError && problem.detail.current) setFound(problem.detail.current as Reviewed);   // look at it as it is now
      setError(explain(problem, t));
    }
    setBusy(false);
  };
  const waiting = found?.state === 'pending';
  const button = (action: 'approve' | 'reject', label: string, main = false) => (
    <button type="button" className={`project-button ${main ? 'project-button--main' : ''}`} data-decide={action}
      disabled={busy || !online || (action === 'reject' && !feedback.trim()) || (action === 'approve' && (!found?.contributor_active || found?.stale))}
      onClick={() => void act(action)}>{unsure === action ? t('saveRetryNow') : t(label)}</button>
  );
  return (
    <FormDialog title={found?.name || t('catalogReview')} t={t} wide busy={busy} error={error} onClose={onClose}
      footer={waiting && <>{button('reject', 'publishReject')}{button('approve', 'publishApprove', true)}</>}>
      {!found ? (!error && <p role="status">{t('loading')}</p>) : <>
        <p><span className="project-badge">{t(`catalogState_${found.state}`)}</span> {t(`catalogKind_${found.kind}`)} · {fill(t('publishRound'), { round: found.round })}
          {found.current_revision && <> · {fill(t('catalogRevision'), { revision: found.current_revision })}</>}</p>
        {!found.contributor_active && <p className="project-note"><TriangleAlert size={18} aria-hidden="true" /> <span>{t('catalogAuthorInactive')}</span></p>}
        {found.stale && <p className="project-note" data-stale><TriangleAlert size={18} aria-hidden="true" /> <span>{t(found.kind === 'new' ? 'catalogStaleNew' : 'catalogStaleCorrection')}</span></p>}
        {found.earlier?.filter(round => round.feedback).map(round => (
          <div key={round.number} className="project-hint"><strong>{fill(t('publishFeedback'), { round: round.number })}</strong>
            <p className="publish-feedback">{round.feedback}</p></div>
        ))}
        {found.fields ? <Compare before={found.kind === 'correction' || found.current ? found.current ?? null : undefined} after={found.fields} />
          : <p className="project-hint">{t('catalogForgotten')}</p>}
        {waiting && <>
          <p className="project-hint">{t('catalogApproveHint')}</p>
          <Field label={t('publishFeedbackField')} hint={t('catalogFeedbackHint')}>
            <textarea rows={3} maxLength={2000} value={feedback} data-feedback-field onChange={event => setFeedback(event.target.value)} />
          </Field>
        </>}
      </>}
    </FormDialog>
  );
}

function ReviewTab() {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [state, setState] = useState<'pending' | 'closed'>('pending');
  const [found, setFound] = useState<Reviewed[] | null>(null);
  const [failed, setFailed] = useState('');
  const [open, setOpen] = useState<string | null>(null);
  const load = useCallback(() => {
    queue(state).then(answer => { setFound(answer.submissions); setFailed(''); }, problem => setFailed(explain(problem, t, 'stashLoadFailed')));
  }, [state, t]);
  useEffect(() => { if (online) { setFound(null); load(); } }, [online, load]);
  return (
    <div data-catalog-queue>
      <div className="publish-tabs" role="group" aria-label={t('catalogReview')}>
        {(['pending', 'closed'] as const).map(value => (
          <button key={value} type="button" className={`project-button ${value === state ? 'project-button--main' : ''}`} aria-pressed={value === state}
            onClick={() => setState(value)}>{t(`catalogQueue_${value}`)}</button>
        ))}
      </div>
      {failed && <p className="project-error" role="alert">{failed} <button type="button" onClick={load} disabled={!online}>{t('saveRetryNow')}</button></p>}
      {!found && !failed && <p role="status">{t('loading')}</p>}
      {found?.length === 0 && <p>{t('catalogQueueEmpty')}</p>}
      <ul className="publish-list">
        {found?.map(item => (
          <li key={item.id} data-reviewed={item.state}>
            <div className="publish-row">
              <button type="button" className="publish-open" onClick={() => setOpen(item.id)}><strong>{item.name || t('catalogForgotten')}</strong></button>
              <span className="project-hint">{item.barcode} · {t(`catalogKind_${item.kind}`)} · {formatDate(item.updated_at, language)}
                {item.stale && <> · {t('catalogStale')}</>}{item.state !== 'pending' && <> · {t(`catalogState_${item.state}`)}</>}</span>
            </div>
          </li>
        ))}
      </ul>
      {open && <Review key={open} id={open} onDecided={load} onClose={() => setOpen(null)} />}
    </div>
  );
}

function Product({ id, onChanged, onClose }: { id: string; onChanged: () => void; onClose: () => void }) {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [found, setFound] = useState<Entry | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const ops = useRef(operations()).current;
  useEffect(() => { entry(id).then(setFound, problem => setError(explain(problem, t, 'stashLoadFailed'))); }, [id]);
  const toggle = async () => {
    if (!found) return;
    const archived = found.state === 'active', key = `${archived}:${found.revision}`;
    setBusy(true);
    setError('');
    try {
      setFound(await offer(found.id, ops.of(key), found.revision, archived));
      ops.done(key);
      onChanged();
    } catch (problem) {
      if (!isUnsure(problem)) ops.done(key);
      setError(explain(problem, t));
    }
    setBusy(false);
  };
  return (
    <FormDialog title={found?.fields.name || t('catalogProducts')} t={t} wide busy={busy} error={error} onClose={onClose}
      footer={found && <button type="button" className="project-button" data-offer={found.state} disabled={busy || !online} onClick={() => void toggle()}>
        {found.state === 'active' ? <><Archive size={16} /> {t('catalogArchive')}</> : <><ArchiveRestore size={16} /> {t('catalogRestore')}</>}</button>}>
      {!found ? (!error && <p role="status">{t('loading')}</p>) : <>
        <p><span className="project-badge">{t(`catalogEntry_${found.state}`)}</span> {fill(t('catalogRevision'), { revision: found.revision })}</p>
        <p className="project-hint">{t(found.state === 'active' ? 'catalogArchiveHint' : 'catalogRestoreHint')}</p>
        <Compare after={found.fields} />
        <h3>{t('catalogHistory')}</h3>
        <ul className="publish-list">
          {found.revisions?.map(item => (
            <li key={item.revision} data-revision={item.revision}>
              <strong>{fill(t('catalogRevision'), { revision: item.revision })}</strong>{' '}
              <span className="project-hint">{formatDate(item.approved_at, language)} · {item.origin === 'import' ? fill(t('catalogFromImport'), { row: item.import_row ?? '' }) : t('catalogFromSuggestion')}</span>
            </li>
          ))}
        </ul>
      </>}
    </FormDialog>
  );
}

function ProductsTab() {
  const { t } = useApp();
  const { online } = useStatus();
  const [search, setSearch] = useState('');
  const [state, setState] = useState<'' | 'active' | 'archived'>('');
  const [found, setFound] = useState<{ entries: Entry[]; total: number } | null>(null);
  const [failed, setFailed] = useState('');
  const [open, setOpen] = useState<string | null>(null);
  const turn = useRef(0);
  const load = useCallback(() => {
    const mine = ++turn.current;
    entries(search, state).then(answer => { if (mine === turn.current) { setFound(answer); setFailed(''); } },
      problem => { if (mine === turn.current) setFailed(explain(problem, t, 'stashLoadFailed')); });
  }, [search, state, t]);
  useEffect(() => { if (!online) return; const timer = setTimeout(load, 200); return () => clearTimeout(timer); }, [online, load]);
  return (
    <div data-catalog-products>
      <div className="stash-filters">
        <input type="search" value={search} placeholder={t('catalogSearch')} aria-label={t('catalogSearch')} onChange={event => setSearch(event.target.value)} />
        <select value={state} aria-label={t('stashShow')} onChange={event => setState(event.target.value as typeof state)}>
          {(['', 'active', 'archived'] as const).map(item => <option key={item} value={item}>{t(item ? `catalogEntry_${item}` : 'all')}</option>)}
        </select>
      </div>
      {failed && <p className="project-error" role="alert">{failed} <button type="button" onClick={load} disabled={!online}>{t('saveRetryNow')}</button></p>}
      {found && <p className="project-hint">{fill(t('catalogTotal'), { count: found.total })}</p>}
      {found?.entries.length === 0 && <p>{t('noResults')}</p>}
      <ul className="publish-list">
        {found?.entries.map(item => (
          <li key={item.id} data-entry={item.id}>
            <div className="publish-row">
              <button type="button" className="publish-open" onClick={() => setOpen(item.id)}><strong>{item.fields.name}</strong></button>
              <span className="project-hint">{item.fields.barcode} · {fill(t('catalogRevision'), { revision: item.revision })}
                {item.state === 'archived' && <> · {t('catalogEntry_archived')}</>}</span>
            </div>
          </li>
        ))}
      </ul>
      {open && <Product key={open} id={open} onChanged={load} onClose={() => setOpen(null)} />}
    </div>
  );
}

/** What a preview is made of, written as the server keeps it with the preview: only the units of mapped measurements, and
 *  no kind for every row when the kind is a column. */
type Setup = { mapping: Record<string, number>; units: Record<string, string>; kind: string };
const setupOf = (mapping: Record<string, number>, units: Record<string, string>, kind: string): Setup => ({
  mapping, units: Object.fromEntries(Object.entries(units).filter(([key, unit]) => key in mapping && unit)), kind: 'kind' in mapping ? '' : kind,
});
const setupText = (setup: Setup) => JSON.stringify([Object.entries(setup.mapping).sort(), Object.entries(setup.units).sort(), setup.kind]);
const RELATIONS = ['new', 'same', 'differs', 'archived', 'invalid', 'duplicate'] as const;
const IMPORT_PAGE = 200;

/** One row of a preview: every fact as the catalog would keep it, beside the approved revision it was compared with. */
function ImportRowDetail({ item }: { item: ImportRow }) {
  const { t } = useApp();
  const [before, setBefore] = useState<Described | null>(null);
  const [failed, setFailed] = useState('');
  useEffect(() => {
    if (!item.entry_id) return undefined;
    let live = true;
    entry(item.entry_id).then(found => {
      if (live) setBefore(found.revisions?.find(revision => revision.revision === item.base_revision)?.fields ?? (found.revision === item.base_revision ? found.fields : null));
    }, problem => { if (live) setFailed(explain(problem, t, 'stashLoadFailed')); });
    return () => { live = false; };
  }, [item.entry_id, item.base_revision, t]);
  return (
    <div className="catalog-inspect" data-inspected={item.row}>
      {item.issues.length > 0 && <ul>{item.issues.map(issue => <li key={`${issue.field}${issue.code}`}>{issue.field && `${issue.field}: `}{t(`catalogIssue_${issue.code}`)}</li>)}</ul>}
      {item.fields && !item.entry_id && <Compare after={item.fields} proposed={t('catalogFromFile')} />}
      {item.fields && item.entry_id && (before ? <Compare before={before} after={item.fields} proposed={t('catalogFromFile')} />
        : failed ? <p className="project-error" role="alert">{failed}</p> : <p className="project-hint">{t('loading')}</p>)}
    </div>
  );
}

/** Mapping, preview and confirmation of one uploaded file. Confirming names the preview on screen, and only while the mapping,
 *  kind and units shown are exactly the ones it was made with; an answer that arrives after a newer one is never shown. */
function ImportDialog({ first, known, onChanged, onClose }: { first: Import; known: Imports; onChanged: () => void; onClose: () => void }) {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [found, setFound] = useState<Import>(first);
  const previewResults = useRef<HTMLParagraphElement>(null);
  const [focusPreview, setFocusPreview] = useState<string | null>(null);
  const [mapping, setMapping] = useState<Record<string, number>>(first.mapping?.mapping ?? catalogColumnSetup(first.columns ?? []).mapping);
  const [units, setUnits] = useState<Record<string, string>>(first.mapping?.units ?? catalogColumnSetup(first.columns ?? []).units);
  const [kind, setKind] = useState(first.mapping?.kind || 'yarn');
  // The choices and the page shown belong to one preview: another preview starts with none of them.
  const [chosen, setChosen] = useState({ preview: first.preview_sha256, skip: false, replace: [] as number[] });
  const [view, setView] = useState({ preview: first.preview_sha256, offset: 0, relation: '' as Relation | '', inspect: null as number | null });
  const [paged, setPaged] = useState<{ key: string; rows: ImportRow[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const ops = useRef(operations()).current;
  const latest = useRef(0);       // the newest request: an older answer never replaces what a newer one showed
  const edited = useRef(false);   // the controls were changed here, so reading the import again leaves them as they are
  const show = useCallback((next: Import, controls: boolean) => {
    setFound(next);
    if (controls && next.mapping) {
      setMapping(next.mapping.mapping);
      setUnits(next.mapping.units);
      setKind(next.mapping.kind || 'yarn');
      edited.current = false;
    }
  }, []);
  useEffect(() => {
    const ticket = ++latest.current;
    importOne(first.id).then(next => { if (ticket === latest.current) show(next, !edited.current); }, () => undefined);
  }, [first.id, show]);

  const open = found.state === 'uploaded' || found.state === 'previewed';
  const looked = found.state === 'previewed' || found.state === 'confirmed';
  const columns = found.columns ?? [];
  const mine = chosen.preview === found.preview_sha256 ? chosen : { preview: found.preview_sha256, skip: false, replace: [] as number[] };
  const at = view.preview === found.preview_sha256 ? view : { preview: found.preview_sha256, offset: 0, relation: '' as const, inspect: null };
  const problems = (found.counts.invalid ?? 0) + (found.counts.duplicate ?? 0);
  const mappedMeasures = MEASURE_FACTS.filter(key => key in mapping);
  const ready = 'barcode' in mapping && 'name' in mapping && mappedMeasures.every(key => units[key]) && (kind || 'kind' in mapping);
  const visible = setupOf(mapping, units, kind);
  const reviewed = found.state !== 'previewed' || (found.mapping !== null && setupText(visible) === setupText(found.mapping));

  // The rows of the preview, a page at a time: the first page comes with the import, the others are read when shown.
  const pageKey = `${found.id}|${found.version}|${found.preview_sha256}|${at.offset}|${at.relation}`;
  const withImport = at.offset === 0 && at.relation === '' && found.rows_shown !== undefined;
  useEffect(() => {
    if (withImport || !looked) return undefined;
    let live = true;
    importRows(found.id, at.offset, at.relation).then(answer => { if (live) setPaged({ key: pageKey, rows: answer.rows }); },
      problem => { if (live) setError(explain(problem, t, 'stashLoadFailed')); });
    return () => { live = false; };
  }, [pageKey, withImport, looked, found.id, at.offset, at.relation, t]);
  const rows = withImport ? found.rows_shown ?? [] : paged?.key === pageKey ? paged.rows : null;
  const total = at.relation ? found.counts[at.relation] ?? 0 : found.rows;
  const go = (change: Partial<typeof at>) => setView({ ...at, inspect: null, ...change });
  useEffect(() => {
    if (!focusPreview || focusPreview !== found.preview_sha256 || !reviewed || !previewResults.current) return;
    previewResults.current.focus({ preventScroll: true });
    previewResults.current.scrollIntoView({ block: 'start' });
    setFocusPreview(null);
  }, [focusPreview, found.preview_sha256, reviewed]);

  const run = async (what: 'preview' | 'confirm' | 'discard') => {
    const key = what === 'preview' ? `preview:${found.version}:${setupText(visible)}`
      : what === 'confirm' ? `confirm:${found.preview_sha256}:${mine.skip}:${[...mine.replace].sort((a, b) => a - b).join(',')}` : `discard:${found.version}`;
    const ticket = ++latest.current;
    setBusy(true);
    setError('');
    try {
      const next = what === 'preview' ? await previewImport(found.id, ops.of(key), { version: found.version, ...visible })
        : what === 'confirm' ? await confirmImport(found.id, ops.of(key), { preview_sha256: found.preview_sha256!, skip_problem_rows: mine.skip, replace: mine.replace })
          : await discardImport(found.id);
      ops.done(key);
      if (ticket === latest.current) {
        show(next, what === 'preview');
        if (what === 'preview') setFocusPreview(next.preview_sha256);
      }
      onChanged();
    } catch (problem) {
      if (!isUnsure(problem)) ops.done(key);
      if (ticket === latest.current && problem instanceof ApiError && problem.detail.current) show(problem.detail.current as Import, false);
      setError(explain(problem, t) + (problem instanceof ApiError && Array.isArray(problem.detail.rows) ? ` ${fill(t('catalogRows'), { rows: (problem.detail.rows as number[]).join(', ') })}` : ''));
    }
    setBusy(false);
  };
  const change = (apply: () => void) => { edited.current = true; apply(); };
  const choose = (field: string) => (event: ChangeEvent<HTMLSelectElement>) => change(() => setMapping(current => {
    const next = { ...current };
    if (event.target.value === '') delete next[field]; else next[field] = Number(event.target.value);
    return next;
  }));

  return (
    <FormDialog title={found.label || t('catalogImport')} t={t} wide busy={busy} error={error} onClose={onClose}
      footer={open && <>
        <button type="button" className="project-button" data-discard disabled={busy || !online} onClick={() => void run('discard')}><Trash2 size={16} /> {t('catalogDiscard')}</button>
        <button type="button" className="project-button" data-preview disabled={busy || !online || !ready} onClick={() => void run('preview')}>{t('catalogPreview')}</button>
        {found.state === 'previewed' && <button type="button" className="project-button project-button--main" data-confirm-import
          disabled={busy || !online || !reviewed || (problems > 0 && !mine.skip)} onClick={() => void run('confirm')}>{t('catalogConfirmImport')}</button>}
      </>}>
      <p><span className="project-badge">{t(`catalogImport_${found.state}`)}</span> {fill(t('catalogImportRows'), { rows: found.rows })} · {formatDate(found.created_at, language)}</p>
      {found.expires_at && open && <p className="project-hint">{fill(t('catalogImportExpires'), { date: formatDate(found.expires_at, language) })}</p>}
      {open && columns.length > 0 && (
        <fieldset className="catalog-mapping" data-mapping disabled={busy}>
          <legend>{t('catalogMapping')}</legend>
          <p className="project-hint">{t('catalogMappingHint')}</p>
          {columns.some((_, index) => !Object.values(mapping).includes(index)) && <p className="project-hint" data-catalog-unmapped>
            {fill(t('catalogUnusedColumns'), { columns: columns.filter((_, index) => !Object.values(mapping).includes(index)).join(', ') })}</p>}
          <div className="stash-form">
            {(['barcode', 'barcode_type', ...FACTS] as string[]).filter(field => known.fields.includes(field)).map(field => (
              <Field key={field} label={field === 'barcode_type' ? t('catalogBarcodeType') : t(FACT_LABELS[field as Fact | 'barcode'])}>
                <select value={mapping[field] ?? ''} data-map={field} onChange={choose(field)}>
                  <option value="">{t(field === 'kind' ? 'catalogKindForAll' : 'catalogNotInFile')}</option>
                  {columns.map((name, index) => <option key={index} value={index}>{name || fill(t('catalogColumn'), { column: index + 1 })}</option>)}
                </select>
              </Field>
            ))}
            {!('kind' in mapping) && (
              <Field label={t('catalogKindForAll')}>
                <select value={kind} data-kind onChange={event => change(() => setKind(event.target.value))}>
                  {(['yarn', 'tool', 'supply'] as const).map(item => <option key={item} value={item}>{t(`lotType_${item}`)}</option>)}
                </select>
              </Field>
            )}
            {mappedMeasures.map(field => (
              <Field key={`unit-${field}`} label={fill(t('catalogUnitOf'), { field: t(FACT_LABELS[field]) })}>
                <select value={units[field] ?? ''} data-unit={field} onChange={event => change(() => setUnits(current => ({ ...current, [field]: event.target.value })))}>
                  <option value="">{t('catalogChooseUnit')}</option>
                  {(known.units[field] ?? []).map(unit => <option key={unit} value={unit}>{unit === 'label' ? t('catalogUnitFromCell') : unit}</option>)}
                </select>
              </Field>
            ))}
          </div>
        </fieldset>
      )}
      {open && found.sample && (
        <details className="catalog-sample" open={found.state === 'uploaded'}>
          <summary>{fill(t('catalogSampleTitle'), { count: found.sample.length })}</summary>
          <div className="catalog-table-wrap"><table className="catalog-rows" data-sample>
            <thead><tr>{columns.map((name, index) => <th key={index} scope="col">{name}</th>)}</tr></thead>
            <tbody>{found.sample.map((cells, row) => <tr key={row}>{cells.map((cell, index) => <td key={index}>{cell}</td>)}</tr>)}</tbody>
          </table></div>
        </details>
      )}
      {looked && <>
        {!reviewed && <p className="project-error" role="alert" data-preview-again>{t('catalogPreviewAgain')}</p>}
        <p data-counts ref={previewResults} tabIndex={-1}>{RELATIONS.filter(key => found.counts[key]).map(key => `${t(`catalogRelation_${key}`)}: ${found.counts[key]}`).join(' · ')}</p>
        {found.counts.outcomes && <p data-outcomes>{Object.entries(found.counts.outcomes).map(([key, value]) => `${t(`catalogOutcome_${key}`)}: ${value}`).join(' · ')}</p>}
        {found.state === 'previewed' && problems > 0 && (
          <label className="catalog-confirm"><input type="checkbox" checked={mine.skip} data-skip disabled={!reviewed} onChange={event => setChosen({ ...mine, skip: event.target.checked })} />
            <span>{fill(t('catalogSkipProblems'), { count: problems })}</span></label>
        )}
        {found.state === 'previewed' && mine.replace.length > 0 && <p data-replace-count>{fill(t('catalogReplaceChosen'), { count: mine.replace.length })}</p>}
        <div className="catalog-pager" data-pager>
          <label>{t('catalogRowsFilter')}{' '}
            <select value={at.relation} data-relation-filter onChange={event => go({ offset: 0, relation: event.target.value as Relation | '' })}>
              <option value="">{t('catalogRowsAll')}</option>
              {RELATIONS.filter(key => found.counts[key]).map(key => <option key={key} value={key}>{`${t(`catalogRelation_${key}`)} (${found.counts[key]})`}</option>)}
            </select>
          </label>
          <span data-rows-shown>{fill(t('catalogRowsShown'), { from: total ? at.offset + 1 : 0, to: Math.min(at.offset + IMPORT_PAGE, total), total })}</span>
          <button type="button" className="project-icon-button" data-page-previous aria-label={t('previousPage')} title={t('previousPage')}
            disabled={at.offset === 0} onClick={() => go({ offset: Math.max(0, at.offset - IMPORT_PAGE) })}><ChevronLeft size={18} /></button>
          <button type="button" className="project-icon-button" data-page-next aria-label={t('nextPage')} title={t('nextPage')}
            disabled={at.offset + IMPORT_PAGE >= total} onClick={() => go({ offset: at.offset + IMPORT_PAGE })}><ChevronRight size={18} /></button>
        </div>
        <div className="catalog-table-wrap"><table className="catalog-rows" data-preview-rows data-reviewed={reviewed || undefined}>
          <caption>{t(found.state === 'confirmed' ? 'catalogOutcomeTitle' : 'catalogPreviewTitle')}</caption>
          <thead><tr><th scope="col">#</th><th scope="col">{t('stashBarcode')}</th><th scope="col">{t('inventoryItemName')}</th><th scope="col">{t('catalogResult')}</th></tr></thead>
          <tbody>
            {rows === null && <tr><td colSpan={4} className="project-hint">{t('loading')}</td></tr>}
            {rows?.map(item => [
              <tr key={item.row} data-row={item.row} data-relation={item.relation}>
                <td>{item.row}</td><td>{item.fields?.barcode ?? ''}</td><td>{item.fields?.name ?? ''}</td>
                <td>
                  {t(`catalogRelation_${item.relation}`)}{item.outcome && <> · {t(`catalogOutcome_${item.outcome}`)}</>}
                  {item.issues.map(issue => <small key={`${issue.field}${issue.code}`} className="project-hint"> {issue.field && `${issue.field}: `}{t(`catalogIssue_${issue.code}`)}</small>)}
                  {found.state === 'previewed' && (item.relation === 'differs' || item.relation === 'archived') && (
                    <label className="catalog-replace"><input type="checkbox" data-replace={item.row} checked={mine.replace.includes(item.row)} disabled={!reviewed}
                      onChange={event => setChosen({ ...mine, replace: event.target.checked ? [...mine.replace, item.row] : mine.replace.filter(row => row !== item.row) })} />
                      {fill(t('catalogReplace'), { revision: item.base_revision ?? '' })}</label>
                  )}
                  <button type="button" className="catalog-inspect-button" data-inspect={item.row} aria-expanded={at.inspect === item.row}
                    onClick={() => setView({ ...at, inspect: at.inspect === item.row ? null : item.row })}>{t('catalogInspect')}</button>
                </td>
              </tr>,
              at.inspect === item.row && <tr key={`${item.row}-detail`} className="catalog-inspect-row"><td colSpan={4}><ImportRowDetail item={item} /></td></tr>,
            ])}
          </tbody>
        </table></div>
      </>}
    </FormDialog>
  );
}

function ImportTab() {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [found, setFound] = useState<Imports | null>(null);
  const [failed, setFailed] = useState('');
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<Import | null>(null);
  const ops = useRef(operations()).current;
  const load = useCallback(() => { imports().then(answer => { setFound(answer); setFailed(''); }, problem => setFailed(explain(problem, t, 'stashLoadFailed'))); }, [t]);
  useEffect(() => { if (online) load(); }, [online, load]);
  const send = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    const key = `${file.name}:${file.size}:${file.lastModified}`;
    setBusy(true);
    setFailed('');
    try {
      const made = await uploadImport(file, ops.of(key));
      ops.done(key);
      load();
      setOpen(made);
    } catch (problem) {
      if (!isUnsure(problem)) ops.done(key);
      setFailed(explain(problem, t));
    }
    setBusy(false);
  };
  return (
    <div data-catalog-imports>
      <p className="project-hint">{found && fill(t('catalogImportHint'), { mb: Math.round(found.limits.bytes / 1024 / 1024), rows: found.limits.rows, columns: found.limits.columns })}</p>
      <p><button type="button" className="project-button" data-catalog-template onClick={() => {
        const url = URL.createObjectURL(new Blob([catalogCsvTemplate()], { type: 'text/csv;charset=utf-8' }));
        const link = document.createElement('a'); link.href = url; link.download = 'stitch-studio-catalog-template.csv'; link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      }}>{t('catalogDownloadTemplate')}</button></p>
      <p className="project-hint">{t('catalogTemplateHint')}</p>
      <label className={`project-button scan-file ${busy || !online ? 'is-disabled' : ''}`}><FileUp size={16} /> {t('catalogUpload')}
        <input type="file" accept=".csv,text/csv" data-upload disabled={busy || !online} onChange={event => void send(event)} /></label>
      {failed && <p className="project-error" role="alert">{failed}</p>}
      <ul className="publish-list">
        {found?.imports.map(item => (
          <li key={item.id} data-import={item.id} data-state={item.state}>
            <div className="publish-row">
              <button type="button" className="publish-open" onClick={() => setOpen(item)}><strong>{item.label || t('catalogImport')}</strong></button>
              <span className="project-hint">{t(`catalogImport_${item.state}`)} · {fill(t('catalogImportRows'), { rows: item.rows })} · {formatDate(item.created_at, language)}</span>
            </div>
          </li>
        ))}
      </ul>
      {open && found && <ImportDialog key={open.id} first={open} known={found} onChanged={load} onClose={() => setOpen(null)} />}
    </div>
  );
}

export default function CatalogSection() {
  const { t } = useApp();
  const { online } = useStatus();
  const [tab, setTab] = useState<Tab>('review');
  return (
    <section className="settings-section catalog-admin" data-catalog-admin>
      <h2>{t('catalogAdmin')}</h2>
      <p className="project-hint">{t('catalogAdminHint')}</p>
      {!online && <p className="project-note">{t('stockNeedsConnection')}</p>}
      <div className="publish-tabs" role="tablist" aria-label={t('catalogAdmin')}>
        {(['review', 'products', 'import'] as const).map(value => (
          <button key={value} type="button" role="tab" aria-selected={value === tab} className={`project-button ${value === tab ? 'project-button--main' : ''}`}
            onClick={() => setTab(value)}>{t(`catalogTab_${value}`)}</button>
        ))}
      </div>
      {tab === 'review' && <ReviewTab />}
      {tab === 'products' && <ProductsTab />}
      {tab === 'import' && <ImportTab />}
    </section>
  );
}
