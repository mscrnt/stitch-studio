import { useCallback, useEffect, useRef, useState } from 'react';
import './library.css';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { ApiError, isOver, newId } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill, formatDate, type Translate } from '../projects/text.ts';
import { FormDialog } from '../stash/parts.tsx';
import { explain, fileSize } from './api.ts';
import NativeDraftDialog from './NativeDraftDialog.tsx';
import type {Approved} from './native.ts';
import {
  cancelExtraction, deleteExtraction, extractionOcrLanguage, FINISHED, listExtractions, loadPages, loadSources, OPEN, ordered, pagePicture, PAGES_AT_ONCE,
  saveExtraction, saveVersion, startExtraction, type Extraction, type PageSlice, type SourcePage, type Sources,
} from './extraction.ts';

const OWN_ERRORS = new Set(['extraction_busy', 'source_not_found', 'extraction_not_found', 'extraction_gone', 'extraction_not_finished', 'operation_reused']);
const say = (reason: unknown, t: Translate) =>
  reason instanceof ApiError && OWN_ERRORS.has(reason.code) ? t(`extractError_${reason.code}`) : explain(reason, t);

type Choice = { revision: string; asset: string };

/** Reads the text of one saved version of an owned pattern, without AI, and shows it beside the original pages. Online only:
 *  nothing of it is kept in this browser unless the person downloads it. */
export default function ExtractionDialog({ recipe, onClose, onOpenProject, onApproved }: {
  recipe: { id: string; title: string }; onClose: () => void; onOpenProject?: (id: string) => void; onApproved?: (approved: Approved) => void;
}) {
  const { t, language } = useApp();
  const [sources, setSources] = useState<Sources | null>(null);
  const [items, setItems] = useState<Extraction[] | null>(null);
  const [days, setDays] = useState(30);
  const [choice, setChoice] = useState<Choice | null>(null);
  const [ocrLanguage, setOcrLanguage] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [confirming, setConfirming] = useState('');
  const [reading, setReading] = useState<Extraction | null>(null);
  const [drafting, setDrafting] = useState<Extraction | null>(null);
  const alive = useRef(true);
  // One id per action until it is answered, so that sending it again after a lost answer repeats it instead of doing it twice.
  const ops = useRef(new Map<string, string>());
  const opFor = (key: string) => ops.current.get(key) ?? ops.current.set(key, newId()).get(key)!;

  const refresh = useCallback(async () => {
    const [found, listed] = await Promise.all([loadSources(recipe.id), listExtractions(recipe.id)]);
    if (!alive.current) return;
    setSources(found);
    setItems(listed.items);
    setDays(listed.days);
    setChoice(current => current ?? first(found));
  }, [recipe.id]);

  useEffect(() => {
    alive.current = true;
    refresh().catch(reason => { if (alive.current) setError(say(reason, t)); });
    return () => { alive.current = false; };
  }, [refresh]);

  const waiting = !!items?.some(item => OPEN.includes(item.status));
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(() => {
      listExtractions(recipe.id).then(listed => { if (alive.current) setItems(listed.items); },
        reason => { if (isOver(reason)) clearInterval(timer); });
    }, 1000);
    return () => clearInterval(timer);
  }, [waiting, recipe.id]);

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
  const start = (picked: Choice, key = `create:${picked.revision}:${picked.asset}`, selected = ocrLanguage) => {
    const file = sources?.revisions.find(item => item.id === picked.revision)?.files.find(item => item.asset_id === picked.asset);
    const profile = selected && file?.kind === 'pdf' ? `community-ocr/3/${selected}` as const : 'community-layout/3';
    const action = `${key}:${profile}`;
    return act(action, () => startExtraction(recipe.id, { operation_id: opFor(action), revision_id: picked.revision, asset_id: picked.asset, profile }));
  };
  const cancel = (item: Extraction) => act(`cancel:${item.id}`, () => cancelExtraction(item.id, opFor(`cancel:${item.id}`)));
  const remove = (item: Extraction) => act(`delete:${item.id}`, async () => {
    await deleteExtraction(item.id, opFor(`delete:${item.id}`));
    setConfirming('');
  });
  const saveNow = () => act('version', async () => { await saveVersion(recipe.id); setChoice(null); });

  if (drafting) {
    return <NativeDraftDialog recipe={recipe} extraction={drafting} onClose={onClose} onOpenProject={onOpenProject} onApproved={onApproved}
      onBack={() => setDrafting(null)} />;
  }

  if (reading) {
    return (
      <FormDialog title={t('extractTitle')} t={t} wide error={error} onClose={onClose}
        footer={<>
          <button type="button" className="project-button" onClick={() => setReading(null)}>{t('back')}</button>
          <button type="button" className="project-button" onClick={() => setDrafting(reading)}>{t('nativeMake')}</button>
        </>}>
        <ExtractionResult item={reading} language={language} t={t} onError={reason => setError(say(reason, t))} />
      </FormDialog>
    );
  }

  const version = (number: number, at: string) => fill(t('extractVersion'), { n: number, date: formatDate(at, language) });
  const chosen = sources?.revisions.find(item => item.id === choice?.revision);
  return (
    <FormDialog title={t('extractTitle')} action={t('extractStart')} t={t} wide busy={busy} error={error} onClose={onClose}
      disabled={!choice} why={t('extractChoose')} onSubmit={() => choice && void start(choice)}>
      <p className="project-hint">{t('extractIntro')}</p>
      {!!sources?.ocr_languages?.length && <label className="project-field">
        <span>{t('ocrChooseLanguage')}</span>
        <select value={ocrLanguage} onChange={event => setOcrLanguage(event.target.value)}>
          <option value="">{t('ocrTextLayerOnly')}</option>
          {sources.ocr_languages.map(code => <option key={code} value={code}>{new Intl.DisplayNames([language], {type: 'language'}).of(code)}</option>)}
        </select>
        <small>{t('ocrExtractionHint')}</small>
      </label>}
      <section aria-labelledby="extract-choose">
        <h3 id="extract-choose">{t('extractChoose')}</h3>
        {!sources && !error && <p role="status">{t('loading')}</p>}
        {sources && sources.current_revision_id === null && (
          <p className="project-hint extract-changed">
            {t('extractNoCurrent')}{' '}
            <button type="button" className="project-button" onClick={() => void saveNow()}>{t('extractSaveNow')}</button>
          </p>
        )}
        {sources?.revisions.length === 0 && <p>{t('historyNone')}</p>}
        <ul className="history-list extract-sources">
          {sources?.revisions.map(revision => (
            <li key={revision.id}>
              <strong>{version(revision.number, revision.captured_at)}</strong>
              {revision.id === sources.current_revision_id && <span className="project-badge">{t('extractNow')}</span>}
              {revision.files.length === 0 && <span>{t('extractNoFiles')}</span>}
              {revision.files.map(file => (
                <label key={file.asset_id} className="extract-file">
                  <input type="radio" name="extract-source" disabled={!file.present}
                    checked={choice?.revision === revision.id && choice.asset === file.asset_id}
                    onChange={() => setChoice({ revision: revision.id, asset: file.asset_id })} />
                  <span>
                    <span className="extract-file-name">{file.filename}</span>
                    <span className="extract-file-meta">{t(`extractRole_${file.role}`)} · {fileSize(file.size)}{!file.present && ` · ${t('extractMissing')}`}</span>
                  </span>
                </label>
              ))}
            </li>
          ))}
        </ul>
        {chosen && choice && (
          <p className="project-hint" role="status">
            {fill(t('extractFrom'), { file: chosen.files.find(file => file.asset_id === choice.asset)?.filename ?? '', n: chosen.number })}
            {chosen.id !== sources?.current_revision_id && ` ${t('extractOlder')}`}
          </p>
        )}
      </section>
      <section aria-labelledby="extract-earlier">
        <h3 id="extract-earlier">{t('extractEarlier')}</h3>
        <p className="project-hint">{fill(t('extractKept'), { days })}</p>
        {items?.length === 0 && <p>{t('extractNone')}</p>}
        <ul className="history-list extract-jobs">
          {items?.map(item => (
            <li key={item.id} data-status={item.status}>
              <strong>{fill(t('extractFrom'), { file: item.filename, n: item.revision_number })}</strong>
              <span className="project-badge">{t(`extractStatus_${item.status}`)}</span>
              <span>{formatDate(item.created_at, language)}</span>
              {OPEN.includes(item.status) && item.progress.total > 0 && (
                <progress max={item.progress.total} value={item.progress.done} aria-label={fill(t('extractProgress'), item.progress)}>
                  {fill(t('extractProgress'), item.progress)}
                </progress>
              )}
              {OPEN.includes(item.status) && <span role="status">{item.progress.total > 0 ? fill(t('extractProgress'), item.progress) : t('extractStatus_queued')}</span>}
              {item.status === 'failed' && <span role="alert">{t(`extractFailure_${item.failure_code ?? 'internal'}`)}</span>}
              {item.status === 'needs_ocr' && <span>{t('extractNeedsOcrAll')}</span>}
              {FINISHED.includes(item.status) && item.page_count !== null && (
                <span>{fill(t('extractSummary'), { pages: item.page_count, uncertain: item.uncertain_pages ?? 0, ocr: item.needs_ocr_pages ?? 0 })}</span>
              )}
              <div className="extract-actions">
                {item.has_result && <button type="button" className="project-button" onClick={() => setReading(item)}>{t('extractOpen')}</button>}
                {item.has_result && FINISHED.includes(item.status) &&
                  <button type="button" className="project-button" onClick={() => setDrafting(item)}>{t('nativeMake')}</button>}
                {OPEN.includes(item.status) && !item.cancel_requested &&
                  <button type="button" className="project-button" onClick={() => void cancel(item)}>{t('extractCancel')}</button>}
                {['failed', 'cancelled', 'interrupted'].includes(item.status) &&
                  <button type="button" className="project-button" onClick={() => void start({ revision: item.revision_id, asset: item.asset_id }, `retry:${item.id}`,
                    extractionOcrLanguage(item.extractor_version))}>
                    {t('extractRetry')}</button>}
                {confirming === item.id
                  ? <button type="button" className="project-button extract-danger" onClick={() => void remove(item)}>{t('extractDeleteConfirm')}</button>
                  : <button type="button" className="project-button" onClick={() => setConfirming(item.id)}>{t('extractDelete')}</button>}
              </div>
            </li>
          ))}
        </ul>
      </section>
    </FormDialog>
  );
}

function first(sources: Sources): Choice | null {
  const revision = sources.revisions.find(item => item.id === sources.current_revision_id) ?? sources.revisions[0];
  const file = revision?.files.find(item => item.present);
  return revision && file ? { revision: revision.id, asset: file.asset_id } : null;
}

const UNCERTAIN = new Set(['rotated_text', 'overlapping_text', 'many_columns_or_table', 'table_like', 'ambiguous_columns']);

/** All pages, a few at a time: the original beside the extracted text, in the proposed order or in the tool's order. */
function ExtractionResult({ item, language, t, onError }: { item: Extraction; language: string; t: Translate; onError: (reason: unknown) => void }) {
  const [number, setNumber] = useState(1);
  const [slices, setSlices] = useState<Map<number, PageSlice>>(new Map());
  const [original, setOriginal] = useState(false);
  const [picture, setPicture] = useState<string | null | 'none'>(null);
  const start = Math.floor((number - 1) / PAGES_AT_ONCE) * PAGES_AT_ONCE + 1;
  const slice = slices.get(start) ?? [...slices.values()][0];
  const total = slice?.total ?? item.page_count ?? 1;
  const page = slices.get(start)?.pages.find(entry => entry.number === number);

  useEffect(() => {
    if (slices.has(start)) return;
    let current = true;
    loadPages(item.id, start).then(answer => { if (current) setSlices(known => new Map(known).set(start, answer)); }, reason => { if (current) onError(reason); });
    return () => { current = false; };
  }, [item.id, start]);

  useEffect(() => {
    if (item.kind !== 'pdf') return;
    let current = true, address = '';
    setPicture(null);
    pagePicture(item.id, number).then(({ data }) => {
      address = URL.createObjectURL(data);
      if (current) setPicture(address); else URL.revokeObjectURL(address);
    }, () => { if (current) setPicture('none'); });
    return () => { current = false; if (address) URL.revokeObjectURL(address); };
  }, [item.id, item.kind, number]);

  const download = (what: 'text' | 'manifest') =>
    saveExtraction(item.id, what, language, original ? 'original' : 'proposed').catch(onError);
  const go = (to: number) => setNumber(Math.min(Math.max(1, to), total));

  return (
    <section className="extract-result" aria-labelledby="extract-result-title">
      <h3 id="extract-result-title">{fill(t('extractFrom'), { file: item.filename, n: item.revision_number })}</h3>
      <p className="extract-label">{t('extractNotChecked')}</p>
      {item.kind === 'pdf' && <p className="project-hint">{t(extractionOcrLanguage(item.extractor_version) ? 'ocrExtractionHint' : 'extractLayerOnly')}</p>}
      <div className="extract-toolbar">
        <div className="extract-pager" role="group" aria-label={t('extractGoTo')}>
          <button type="button" className="project-icon-button" onClick={() => go(number - 1)} disabled={number <= 1} aria-label={t('extractPrevious')}>
            <ChevronLeft size={20} /></button>
          <label>
            <span className="extract-hidden">{t('extractGoTo')}</span>
            <select value={number} onChange={event => go(Number(event.target.value))}>
              {Array.from({ length: total }, (_, index) => <option key={index} value={index + 1}>{fill(t('extractPage'), { n: index + 1, total })}</option>)}
            </select>
          </label>
          <button type="button" className="project-icon-button" onClick={() => go(number + 1)} disabled={number >= total} aria-label={t('extractNext')}>
            <ChevronRight size={20} /></button>
        </div>
        <fieldset className="extract-order">
          <legend className="extract-hidden">{t('extractOrder')}</legend>
          <label><input type="radio" name="extract-order" checked={!original} onChange={() => setOriginal(false)} /> {t('extractOrderProposed')}</label>
          <label><input type="radio" name="extract-order" checked={original} onChange={() => setOriginal(true)} /> {t('extractOrderOriginal')}</label>
        </fieldset>
        <div className="extract-downloads">
          <button type="button" className="project-button" onClick={() => void download('text')}>{t('extractDownloadText')}</button>
          <button type="button" className="project-button" onClick={() => void download('manifest')}>{t('extractDownloadJson')}</button>
        </div>
      </div>
      {!page ? <p role="status">{t('loading')}</p> : (
        <div className="extract-compare" data-page={page.number} data-layout={page.layout}>
          <figure className="extract-original">
            <figcaption>{t('extractOriginal')}</figcaption>
            {item.kind === 'pdf'
              ? picture && picture !== 'none' ? <img src={picture} alt={fill(t('extractPage'), { n: number, total })} />
                : picture === 'none' ? <p className="project-hint">{t('extractNoPicture')}</p> : <p role="status">{t('loading')}</p>
              : <pre className="extract-plain">{page.lines.map(line => line.text + (line.eol ?? '')).join('')}</pre>}
          </figure>
          <div className="extract-text">
            <h4>{t('extractText')}</h4>
            <PageNotes page={page} t={t} />
            <ol className="extract-regions">
              {ordered(page, original).map(region => (
                <li key={region.id} data-kind={region.kind}>
                  {region.kind !== 'body' && region.kind !== 'line' && region.kind !== 'blank' &&
                    <span className="project-badge">{t(`extractKind_${region.kind}`)}</span>}
                  <p>{region.text}</p>
                </li>
              ))}
            </ol>
          </div>
        </div>
      )}
    </section>
  );
}

function PageNotes({ page, t }: { page: SourcePage; t: Translate }) {
  return <>
    {page.ocr && <p className="extract-note" role="note" data-ocr-notice>{t('ocrReviewNotice')}</p>}
    {page.status === 'needs_ocr' && <p className="extract-note" role="note">{t('extractNeedsOcr')}</p>}
    {page.diagnostics.map(item => item.code === 'reading_order_uncertain'
      ? <p key={item.code} className="extract-note" role="note">{fill(t('extractUncertain'), { reason: t(UNCERTAIN.has(item.reason) ? `extractReason_${item.reason}` : 'extractReason_other') })}</p>
      : item.code === 'graphics_not_interpreted' ? <p key={item.code} className="extract-note" role="note">{t('extractGraphics')}</p>
        : item.code === 'text_outside_page' ? <p key={item.code} className="project-hint">{t('extractClipped')}</p> : null)}
  </>;
}
