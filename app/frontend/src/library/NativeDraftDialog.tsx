import { useCallback, useEffect, useId, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react';
import './library.css';
import { ApiError, isOver, newId } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill, formatDate, type Translate } from '../projects/text.ts';
import NewProjectDialog from '../projects/NewProjectDialog.tsx';
import ProjectChooser from '../projects/ProjectChooser.tsx';
import NativeFigurePicker from './NativeFigurePicker.tsx';
import PatternImportWizard from './PatternImportWizard.tsx';
import NativeFigures from '../projects/NativeFigures.tsx';
import SourceReadingsDialog from './SourceReadingsDialog.tsx';
import { appliedNativeFields, putNativeFields, type NativeFields, type NativeFieldDrafts } from './nativeFields.ts';
import { CardError, makeSourceCard, splitSourceCard, joinSourceCards, keepOriginalWording, type CardChange } from './nativeCards.ts';
import { FormDialog } from '../stash/parts.tsx';
import { explain } from './api.ts';
import { extractionOcrLanguage, type Extraction } from './extraction.ts';
import {
  approveDraft, cancelDraft, countFor, deleteDraft, diagnosticContext, downloadApproved, downloadDraft, draftPicture, DRAFT_OPEN, EXCLUSION_REASONS, fresh, listDrafts,
  marked, nodes, PAGE_DECISIONS, readDraft, rebase, sameReview, saveDraft, sha256, spansOf, startDraft, statementOf, withEntry, withoutEntry,
  type Approved, type Craft, type Diagnostic, type DocumentAnswer, type Draft, type Node, type Review, type Section, type Terms,
} from './native.ts';

const OWN_ERRORS = new Set(['native_busy', 'too_many_drafts', 'source_not_found', 'native_draft_not_found', 'native_draft_gone', 'operation_reused',
  'draft_approved', 'draft_not_open', 'not_approvable', 'draft_edit_limit', 'invalid_review', 'draft_too_large', 'source_missing', 'source_changed',
  'manifest_invalid', 'document_invalid', 'check_timeout', 'check_memory_limit', 'check_failed', 'source_not_reviewed']);
const say = (reason: unknown, t: Translate) =>
  reason instanceof ApiError && OWN_ERRORS.has(reason.code) ? t(`nativeError_${reason.code}`) : explain(reason, t);

type Pattern = { id: string; title: string };

/** Reads a finished source text into a written-pattern draft (stitch-native/1), then lets its person check it against the
 *  source, correct or classify what it could not read, and approve it into a new version of the pattern. Online only. */
export default function NativeDraftDialog({ recipe, extraction, onBack, onClose, onOpenProject, onApproved }: {
  recipe: Pattern; extraction: Extraction; onBack: () => void; onClose: () => void; onOpenProject?: (id: string) => void; onApproved?: (approved: Approved) => void;
}) {
  const { t, language } = useApp();
  const [items, setItems] = useState<Draft[] | null>(null);
  const [more, setMore] = useState<string | null>(null);
  const [days, setDays] = useState(30);
  const [craft, setCraft] = useState<Craft>('knitting');
  const [terms, setTerms] = useState<Terms>('unknown');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [confirming, setConfirming] = useState('');
  const [open, setOpen] = useState<string | null>(null);
  const alive = useRef(true);
  const ops = useRef(new Map<string, string>());
  const opFor = (key: string) => ops.current.get(key) ?? ops.current.set(key, newId()).get(key)!;

  const refresh = useCallback(async () => {
    const listed = await listDrafts(recipe.id);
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

  const waiting = !!items?.some(item => DRAFT_OPEN.includes(item.status));
  useEffect(() => {
    if (!waiting || open) return;
    const timer = setInterval(() => {
      listDrafts(recipe.id).then(listed => { if (alive.current) { setItems(listed.items); setMore(listed.next); } },
        reason => { if (isOver(reason)) clearInterval(timer); });
    }, 1000);
    return () => clearInterval(timer);
  }, [waiting, open, recipe.id]);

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
  const start = (settings: { craft: Craft; terminology: Terms }, givenKey?:string, profile:Review['profile']|null='community-en/12') => {
    const key=givenKey??`create:${settings.craft}:${settings.terminology}:${profile}`;
    return act(key, () => startDraft(recipe.id, { operation_id: opFor(key), extraction_id: extraction.id, language: 'en', ...(profile?{profile}:{}), ...settings }));
  };
  const loadMore = () => more && act('more', async () => {
    const listed = await listDrafts(recipe.id, more);
    setItems(current => [...(current ?? []), ...listed.items]);
    setMore(listed.next);
  });

  if (open) {
    return <DraftReview id={open} recipe={recipe} t={t} onClose={onClose} onOpenProject={onOpenProject} onApproved={onApproved}
      onBack={() => { setOpen(null); void refresh().catch(() => undefined); }} />;
  }

  return (
    <FormDialog title={t('nativeTitle')} action={t('nativeStart')} t={t} wide busy={busy} error={error} onClose={onClose}
      footer={<button type="button" className="project-button" onClick={onBack}>{t('back')}</button>} onSubmit={() => void start({ craft, terminology: terms })}>
      <p className="project-hint">{t('nativeIntro')}</p>
      <p className="project-hint">{fill(t('extractFrom'), { file: extraction.filename, n: extraction.revision_number })}</p>
      <fieldset className="extract-order native-choice">
        <legend>{t('nativeCraft')}</legend>
        {(['knitting', 'crochet'] as const).map(value => (
          <label key={value}><input type="radio" name="native-craft" checked={craft === value} onChange={() => setCraft(value)} /> {t(`nativeCraft_${value}`)}</label>
        ))}
      </fieldset>
      <label className="project-field">
        <span>{t('nativeTerms')}</span>
        <select value={terms} onChange={event => setTerms(event.target.value as Terms)}>
          {(['unknown', 'us', 'uk'] as const).map(value => <option key={value} value={value}>{t(`nativeTerms_${value}`)}</option>)}
        </select>
        <small>{t('nativeTermsHint')}</small>
      </label>
      <section aria-labelledby="native-earlier">
        <h3 id="native-earlier">{t('nativeEarlier')}</h3>
        <p className="project-hint">{fill(t('nativeKept'), { days })}</p>
        {!items && !error && <p role="status">{t('loading')}</p>}
        {items?.length === 0 && <p>{t('nativeNone')}</p>}
        <ul className="history-list native-drafts">
          {items?.map(item => (
            <li key={item.id} data-status={item.status}>
              <strong>{fill(t('extractFrom'), { file: item.filename, n: item.revision_number })}</strong>
              <span className="project-badge">{t(`nativeStatus_${item.status}`)}</span>
              <span>{t(`nativeCraft_${item.settings.craft}`)} · {t(`nativeTerms_${item.settings.terminology}`)} · {formatDate(item.created_at, language)}</span>
              {DRAFT_OPEN.includes(item.status) && <span role="status">{t(`nativeStatus_${item.status}`)}</span>}
              {item.status === 'failed' && <span role="alert">{t(`nativeFailure_${item.failure_code ?? 'internal'}`)}</span>}
              {item.version > 0 && <span>{fill(t('nativeCounts'), { version: item.version, blocking: item.blocking ?? 0, advisory: item.advisory ?? 0 })}</span>}
              {item.status === 'approved' && item.approved_number !== null && <span>{fill(t('nativeApprovedAs'), { n: item.approved_number })}</span>}
              <div className="extract-actions">
                {item.version > 0 && <button type="button" className="project-button" onClick={() => setOpen(item.id)}>{t('nativeOpen')}</button>}
                {DRAFT_OPEN.includes(item.status) && !item.cancel_requested &&
                  <button type="button" className="project-button" onClick={() => void act(`cancel:${item.id}`, () => cancelDraft(item.id, opFor(`cancel:${item.id}`)))}>
                    {t('nativeCancel')}</button>}
                {['failed', 'cancelled', 'interrupted'].includes(item.status) &&
                  <button type="button" className="project-button" onClick={() => void start(item.settings, `retry:${item.id}`,item.profile??null)}>{t('extractRetry')}</button>}
                {confirming === item.id
                  ? <button type="button" className="project-button extract-danger" onClick={() => void act(`delete:${item.id}`, async () => {
                    await deleteDraft(item.id, opFor(`delete:${item.id}`));
                    setConfirming('');
                  })}>{t('nativeDeleteConfirm')}</button>
                  : <button type="button" className="project-button" onClick={() => setConfirming(item.id)}>{t('extractDelete')}</button>}
              </div>
            </li>
          ))}
        </ul>
        {more && <button type="button" className="project-button" onClick={() => void loadMore()}>{t('nativeMore')}</button>}
      </section>
    </FormDialog>
  );
}

type Selected = { node?: string; page?: number; size?: number };

/** One draft: the source beside what was read from it, the problems, the person's decisions, saving and approving. */
export function DraftReview(props: {
  id: string; recipe: Pattern; t: Translate; onBack: () => void; onClose: () => void; onOpenProject?: (id: string) => void;
  onApproved?: (approved: Approved) => void;
}) {
  const [detailed,setDetailed]=useState(false);
  return detailed?<DetailedDraftReview {...props} onGuided={()=>setDetailed(false)}/>:
    <PatternImportWizard {...props} onAdvanced={()=>setDetailed(true)}/>;
}

function DetailedDraftReview({ id, recipe, t, onBack, onClose, onOpenProject, onApproved, onGuided }: {
  id: string; recipe: Pattern; t: Translate; onBack: () => void; onClose: () => void; onOpenProject?: (id: string) => void;
  onApproved?: (approved: Approved) => void;
  onGuided: () => void;
}) {
  const [answer, setAnswer] = useState<DocumentAnswer | null>(null);
  const [review, setReview] = useState<Review | null>(null);
  const [size, setSize] = useState(0);
  const [selected, setSelected] = useState<Selected>({});
  const [page, setPage] = useState(1);
  const [seen, setSeen] = useState<Set<number>>(new Set([1]));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [conflict, setConflict] = useState<Draft | null>(null);
  const [note, setNote] = useState('');
  const [previewing, setPreviewing] = useState(false);
  const [approved, setApproved] = useState<Approved | null>(null);
  const [starting, setStarting] = useState(false);
  const [choosing, setChoosing] = useState(false);   // Add to project, with this approved version (ST-160)
  const [sourceTools,setSourceTools]=useState(false);
  const [keepPictures,setKeepPictures]=useState(true);
  const [fieldDrafts,setFieldDrafts]=useState<NativeFieldDrafts>({});
  const [compareView,setCompareView]=useState<'edit'|'source'>('edit');
  const [advanced,setAdvanced]=useState(true);
  const guidedSave=useRef(false);
  const editor=useRef<HTMLDivElement>(null);
  const editFocus=useRef<{element:HTMLInputElement|HTMLTextAreaElement;start:number|null;end:number|null}|null>(null);
  const rememberField=(target:EventTarget)=>{
    if(target instanceof HTMLInputElement||target instanceof HTMLTextAreaElement)editFocus.current={element:target,start:target.selectionStart,end:target.selectionEnd};
  };
  const showEditor=()=>{
    setCompareView('edit');
    requestAnimationFrame(()=>{const at=editFocus.current;if(!at?.element.isConnected)return;at.element.focus({preventScroll:true});
      if(at.start!==null&&at.end!==null)at.element.setSelectionRange(at.start,at.end);at.element.scrollIntoView({block:'nearest',inline:'nearest'});});
  };
  const compareKey=(event:ReactKeyboardEvent<HTMLElement>)=>{
    if(event.key==='Escape'&&compareView==='source'&&matchMedia('(max-width:1099px)').matches&&event.target instanceof Element
      &&event.target.closest('.project-dialog')===event.currentTarget.closest('.project-dialog')){
      event.preventDefault();event.stopPropagation();showEditor();
    }
  };
  const alive = useRef(true);
  const ops = useRef(new Map<string, string>());
  const opFor = (key: string) => ops.current.get(key) ?? ops.current.set(key, newId()).get(key)!;

  const load = useCallback(async (keep?: { base: Review; mine: Review }) => {
    const read = await readDraft(id);
    if (!alive.current) return;
    setAnswer(read);
    if (keep) {
      const { review: merged, dropped } = rebase(read.document.review, keep.base, keep.mine);
      setReview(merged);
      setNote(dropped ? fill(t('nativeConflictDropped'), { n: dropped }) : '');
    } else {
      setReview(read.document.review);
    }
  }, [id]);

  useEffect(() => {
    alive.current = true;
    load().catch(reason => { if (alive.current) setError(say(reason, t)); });
    return () => { alive.current = false; };
  }, [load]);

  const doc = answer?.document;
  const draft = answer?.draft;
  const index = useMemo(() => doc ? nodes(doc) : new Map(), [doc]);
  const hasFieldDrafts=Object.keys(fieldDrafts).length>0;
  const dirty = hasFieldDrafts || !!doc && !!review && !sameReview(review, doc.review);
  const fieldKey=selected.node??`page:${selected.page??''}`;
  const pendingNodes=new Set(Object.keys(fieldDrafts).filter(key=>!key.startsWith('page:')).map(key=>index.get(key)?.top.id??key));
  const pages = doc?.source.pages ?? [];
  const goPage = (to: number) => { setPage(to); setSeen(known => new Set(known).add(to)); };

  const choose = (target: Selected, focusEditor=true) => {
    setCompareView('edit');
    setSelected({ node: target.node, page: target.page });
    if (target.size !== undefined) setSize(target.size);
    const found = target.node ? index.get(target.node) : null;
    const region = found ? [...spansOf(found.top).keys()][0] : undefined;
    const onPage = region ? doc?.source.regions.find(item => item.id === region)?.page : target.page;
    if (onPage) goPage(onPage);
    if(focusEditor)requestAnimationFrame(()=>{
      const decision=editor.current?.querySelector<HTMLElement>('.native-decide');
      if(!decision)return;
      decision.scrollIntoView({block:'start'});
      decision.focus({preventScroll:true});
    });
  };

  useEffect(() => {
    if (!doc || selected.node || selected.page) return;
    const step=doc.sections.flatMap(section=>section.items).find(node=>['setup','row','ref','work'].includes(String(node.type)));
    if (!advanced && step) { choose({node:step.id},false); return; }
    const notes = doc.diagnostics.filter(item => item.severity === 'blocking');
    const first = notes.find(item => item.node) ?? notes.find(item => item.page);
    if (first) choose(first.node ? { node: first.node, size: first.size } : { page: first.page }, false);
  }, [doc, selected.node, selected.page]);

  useEffect(()=>{
    if(!guidedSave.current||hasFieldDrafts||!dirty||busy)return;
    guidedSave.current=false;
    void save();
  },[review,hasFieldDrafts,busy]);

  const save = async (nextReview=review,pick?:string,organize=false) => {
    if (!draft || !nextReview || !answer || hasFieldDrafts) return;
    organize=organize||(answer.document.review.profile==='community-en/12'&&nextReview.profile==='source-cards/1');
    setReview(nextReview);
    setBusy(true);
    setError('');
    setNote('');
    const key = `save:${answer.version}:${JSON.stringify(nextReview)}:${organize}`;
    try {
      await saveDraft(id, { operation_id: opFor(key), base_version: answer.version, base_sha256: answer.document_sha256, review:nextReview,...(organize?{organize:true}:{}) });
      ops.current.delete(key);
      await load();
      if(alive.current&&pick){setSelected({node:pick});setCompareView('edit');}
    } catch (reason) {
      if (!alive.current) return;
      if (reason instanceof ApiError && reason.code === 'stale_draft') setConflict((reason.detail.current ?? null) as Draft | null);
      else setError(say(reason, t));
    } finally {
      if (alive.current) setBusy(false);
    }
  };

  const reshape=async(work:()=>Promise<CardChange>)=>{
    if(hasFieldDrafts)return;
    setBusy(true);setError('');
    try{const next=await work();await save(next.review,next.node);}
    catch(reason){if(alive.current)setError(reason instanceof CardError?t(`nativeCardsError_${reason.code}`):say(reason,t));}
    finally{if(alive.current)setBusy(false);}
  };

  const takeNewer = async (keepMine: boolean) => {
    if (!doc || !review) return;
    setBusy(true);
    try {
      await load(keepMine ? { base: doc.review, mine: review } : undefined);
      setConflict(null);
    } catch (reason) {
      if (alive.current) setError(say(reason, t));
    } finally {
      if (alive.current) setBusy(false);
    }
  };

  const approve = async () => {
    if (!draft || !answer) return;
    setBusy(true);
    setError('');
    const key = `approve:${answer.version}`;
    try {
      const made = await approveDraft(id, { operation_id: opFor(key), version: answer.version, document_sha256: answer.document_sha256,
        source_revision_id: draft.revision_id, manifest_sha256: draft.manifest_sha256, source_reviewed: true });
      ops.current.delete(key);
      if (alive.current) { setApproved(made); onApproved?.(made); }
    } catch (reason) {
      if (!alive.current) return;
      if (reason instanceof ApiError && reason.code === 'stale_draft') setConflict((reason.detail.current ?? null) as Draft | null);
      else setError(say(reason, t));
    } finally {
      if (alive.current) setBusy(false);
    }
  };

  const back = <button type="button" className="project-button" onClick={onBack} disabled={busy||dirty}>{t('back')}</button>;

  if (approved) {
    return <>
      <FormDialog title={t('nativeTitle')} t={t} wide onClose={onClose} footer={back}>
        <p className="project-note" role="status">{fill(t('nativeApprovedDone'), { n: approved.revision.number, source: approved.revision.source_number })}</p>
        <p className="project-hint">{t('nativeApprovedProjects')}</p>
        <div className="extract-actions">
          <button type="button" className="project-button" onClick={() => void downloadApproved(recipe.id, approved.revision.id).catch(reason => setError(say(reason, t)))}>
            {t('nativeDownloadApproved')}</button>
          <button type="button" className="project-button project-button--main" data-native-add-project onClick={() => setChoosing(true)}>{t('projectAddTitle')}</button>
        </div>
        {error && <p className="project-error" role="alert">{error}</p>}
      </FormDialog>
      {choosing && <ProjectChooser pattern={recipe} revision={approved.revision.id} onClose={() => setChoosing(false)}
        onOpen={id => { setChoosing(false); onClose(); onOpenProject?.(id); }} onNew={() => { setChoosing(false); setStarting(true); }} />}
      {starting && <NewProjectDialog pattern={recipe} revision={approved.revision.id} onClose={() => setStarting(false)}
        onCreated={project => { setStarting(false); onClose(); onOpenProject?.(project.id); }} />}
    </>;
  }

  if (!doc || !draft || !review || !answer) {
    return <FormDialog title={t('nativeTitle')} t={t} wide error={error} onClose={onClose} footer={back}><p role="status">{t('loading')}</p></FormDialog>;
  }

  const sizes = doc.sizes.labels;
  const sizeName = (at: number) => sizes[at]?.label ?? t('nativeOneSize');
  const blocking = doc.diagnostics.filter(item => item.severity === 'blocking');
  const advisory = doc.diagnostics.filter(item => item.severity === 'advisory');
  const nextCheck=blocking.find(item=>item.node)??blocking.find(item=>item.page);
  const isOpen = draft.status === 'open';
  const approvable = isOpen && !dirty && doc.summary.approvable && answer.version === draft.version;
  const why = !isOpen ? t(`nativeStatus_${draft.status}`) : dirty ? t('nativeWhySave') : !doc.summary.approvable ? t('nativeWhyBlocking')
    : '';

  if (previewing && approvable) {
    return (
      <FormDialog title={t('nativeApproveTitle')} action={t('nativeApprove')} t={t} wide busy={busy} error={error} onClose={onClose}
        onSubmit={() => void approve()}
        footer={<button type="button" className="project-button" onClick={() => setPreviewing(false)} disabled={busy}>{t('back')}</button>}>
        <p>{fill(t('nativeApproveWhat'), { version: answer.version, source: draft.revision_number, file: draft.filename })}</p>
        <ul className="native-facts">
          <li>{t('nativeApproveFiles')}</li>
          <li>{t('nativeApproveProjects')}</li>
          <li>{t('nativeApproveNotTested')}</li>
        </ul>
        {advisory.length > 0 && <details className="iw-details" data-native-final-notes>
          <summary>{fill(t('nativeAdvisory'), { n: advisory.length })}</summary>
          <Problems items={advisory} doc={doc} t={t} sizeName={sizeName} onPick={() => setPreviewing(false)} />
        </details>}
        <details className="iw-details"><summary>{t('details')}</summary>
          <p className="project-hint">{fill(t('nativeDocumentHash'), { sha: answer.document_sha256.slice(0, 12) })}</p>
        </details>
      </FormDialog>
    );
  }

  const found = selected.node ? index.get(selected.node) : null;
  const highlight = found ? spansOf(found.top as Node) : new Map<string, [number, number][]>();
  const shownPage = pages.find(item => item.number === page) ?? pages[0];
  const regions = doc.source.regions.filter(item => item.page === shownPage?.number);
  const decisions = review.corrections.length + review.classifications.length + review.pages.length+(review.figures?.length??0);

  return (<>
    <FormDialog title={t(advanced?'nativeTitle':'nativeImportResult')} action={advanced?t('nativeSave'):undefined} t={t} wide busy={busy} dirty={dirty} done={!dirty} error={error} onClose={onClose}
      disabled={advanced&&(!dirty || !isOpen || hasFieldDrafts)} why={advanced?(!isOpen ? t(`nativeStatus_${draft.status}`) : hasFieldDrafts ? t('nativeWhyApply') : t('nativeWhyNothing')):''} onSubmit={advanced?() => void save():undefined}
      footer={<>
        {isOpen && <button type="button" className="project-button project-button--main" disabled={!approvable} aria-describedby="native-why-approve"
          onClick={() => setPreviewing(true)}>{t('nativeReviewApproval')}</button>}
      </>}>
      {conflict && (
        <div className="project-note native-conflict" role="alert">
          <p>{fill(t('nativeConflict'), { version: conflict.version })}</p>
          <div className="extract-actions">
            <button type="button" className="project-button" onClick={() => void takeNewer(true)}>{t('nativeConflictKeep')}</button>
            <button type="button" className="project-button" onClick={() => void takeNewer(false)}>{t('nativeConflictDiscard')}</button>
          </div>
        </div>
      )}
      <div className="extract-actions"><button type="button" className="project-button" data-native-mode={advanced?'advanced':'guided'} disabled={dirty||busy} onClick={()=>{setAdvanced(true);onGuided();}}>{t('nativeGuidedMode')}</button></div>
      {note && <p className="project-note" role="status">{note}</p>}
      {sizes.length > 1 && (
        <label className="project-field native-size">
          <span>{t('nativeSize')}</span>
          <select value={size} onChange={event => setSize(Number(event.target.value))}>
            {sizes.map((label, at) => <option key={label.id} value={at}>{label.label ?? t('nativeOneSize')}</option>)}
          </select>
        </label>
      )}
      {!advanced&&<p className="project-hint" data-guided-import>{t('nativeGuidedIntro')}</p>}
      {isOpen&&blocking.length>0&&['community-en/12','source-cards/1'].includes(review.profile??'')&&<p className="project-hint">{t('nativeKeepOriginalHint')}</p>}
      {blocking.length>0&&<div className="extract-actions">
        {isOpen&&['community-en/12','source-cards/1'].includes(review.profile??'')&&<button type="button" className="project-button" disabled={dirty||busy}
          onClick={()=>void reshape(()=>keepOriginalWording(doc,review,t('nativeKeepOriginalNote'),draft.kind==='pdf'&&keepPictures,n=>fill(t('readerSourcePage'),{n}))) }>{t('nativeMakeRemainingSteps')}</button>}
      </div>}
      <div className="native-compare-tabs" role="group" aria-label={t('nativeCompareViews')} onKeyDownCapture={compareKey}>
        <button type="button" className="project-button" aria-pressed={compareView==='edit'} onClick={showEditor}>{t(isOpen?'nativeEditView':'nativeOutline')}</button>
        <button type="button" className="project-button" aria-pressed={compareView==='source'} onClick={()=>setCompareView('source')}>{t('extractOriginal')}</button>
      </div>
      <div className="extract-compare native-compare" data-view={compareView} onKeyDownCapture={compareKey}>
        <SourcePane draftId={id} doc={doc} page={shownPage?.number ?? 1} regions={regions} highlight={highlight} t={t} onPage={goPage}
          kind={draft.kind} seen={seen} active={compareView==='source'} />
        <div className="native-edit-column" ref={editor} onFocusCapture={event=>rememberField(event.target)} onBlurCapture={event=>rememberField(event.target)}>
          {isOpen && (selected.node || selected.page) && (
            <Decide key={fieldKey} doc={doc} review={review} selected={selected} t={t} draftId={id}
              guided={!advanced}
              fields={fieldDrafts[fieldKey]} onFields={(fields,base)=>setFieldDrafts(known=>putNativeFields(known,fieldKey,fields,base))}
              onApplied={(fields,base,used)=>setFieldDrafts(known=>appliedNativeFields(known,fieldKey,fields,base,used))}
              onFocusSource={()=>choose(selected,false)} onShape={work=>void reshape(work)} shapeDisabled={hasFieldDrafts}
              onReset={()=>setFieldDrafts(known=>{const next={...known};delete next[fieldKey];return next})} onChange={next=>{guidedSave.current=!advanced;setReview(next);}}/>
          )}
          {hasFieldDrafts&&<div className="project-note" role="status"><p>{t('nativeWhyApply')}</p>
            <button type="button" className="project-button" onClick={()=>{const key=Object.keys(fieldDrafts)[0];if(key)choose(key.startsWith('page:')?{page:Number(key.slice(5))}:{node:key})}}>{t('nativeFinishEdit')}</button></div>}
          <div className="extract-text native-outline">
            <h4>{t('nativeOutline')}</h4>
            <Outline sections={doc.sections} selected={selected.node} pending={pendingNodes} size={size} t={t} onPick={node => choose({ node })} />
          </div>
        </div>
      </div>
      {advanced&&blocking.length>0&&nextCheck&&<button type="button" className="project-button" data-native-review-next
        onClick={()=>choose(nextCheck.node?{node:nextCheck.node,size:nextCheck.size}:{page:nextCheck.page})}>{t('nativeNextCheck')}</button>}
      {extractionOcrLanguage(doc.source.extractor_version) && <p className="extract-note" role="note" data-ocr-notice>{t('ocrExtractionHint')}</p>}
      <p className="project-hint" id="native-why-approve" role="status" hidden={!advanced}>
        {fill(t('nativeCounts'), { version: answer.version, blocking: blocking.length, advisory: advisory.length })}
        {why && ` · ${why}`}
      </p>
      {isOpen&&draft.kind==='pdf'&&review.profile==='community-en/12'&&doc.settings.language==='en'&&<div>
        <button type="button" className="project-button" data-native-source-tools disabled={dirty||busy} onClick={()=>setSourceTools(true)}>{t('sourceReadingsTitle')}</button>
        {dirty&&<p className="project-hint">{t('sourceReadingsSaveFirst')}</p>}
      </div>}
      <section aria-labelledby="native-problems" hidden={!advanced}>
        <h3 id="native-problems">{fill(t('nativeBlocking'), { n: blocking.length })}</h3>
        {isOpen&&blocking.length>0&&['community-en/12','source-cards/1'].includes(review.profile??'')&&<details className="iw-details" data-native-keep-original>
          <summary>{t('nativeKeepOriginal')}</summary>
          {draft.kind==='pdf'&&doc.source.pages.some(page=>page.graphics)&&<label className="project-check">
            <input type="checkbox" checked={keepPictures} onChange={event=>setKeepPictures(event.target.checked)}/>{t('nativeKeepPictures')}
          </label>}
          {dirty&&<p className="project-hint">{t('nativeWhyApply')}</p>}
        </details>}
        {blocking.length === 0 ? <p className="project-hint">{t('nativeNoBlocking')}</p>
          : blocking.length>5 ? <>
            <details className="iw-details native-review-checks" data-native-review-checks>
              <summary>{fill(t('nativeAllChecks'),{n:blocking.length})}</summary>
              <Problems items={blocking} doc={doc} t={t} sizeName={sizeName} onPick={choose}/>
            </details>
          </> : <Problems items={blocking} doc={doc} t={t} sizeName={sizeName} onPick={choose} />}
        {advisory.length > 0 && <details className="iw-details">
          <summary>{fill(t('nativeAdvisory'), { n: advisory.length })}</summary>
          <Problems items={advisory} doc={doc} t={t} sizeName={sizeName} onPick={choose} />
        </details>}
      </section>
      <div className="extract-downloads">{back}
        {advanced&&<button type="button" className="project-button" onClick={() => void downloadDraft(id, answer.version).catch(reason => setError(say(reason, t)))}>{t('nativeDownloadDraft')}</button>}
      </div>
      {advanced && decisions > 0 && (
        <section aria-labelledby="native-decisions">
          <h3 id="native-decisions">{fill(t('nativeDecisions'), { n: decisions })}</h3>
          <ul className="history-list native-decisions">
            {review.corrections.map(entry => <li key={entry.id}>
              <strong>{t('nativeCorrected')}</strong><span>{entry.text}</span><span>{entry.reason}</span>
              {isOpen && <div><button type="button" className="project-button" onClick={() => setReview(withoutEntry(review, 'corrections', entry.id))}>{t('nativeRemove')}</button></div>}
            </li>)}
            {review.classifications.map(entry => <li key={entry.id}>
              <strong>{entry.as === 'card' ? t('nativeCardsNeedsReview') : entry.as === 'heading' ? t('nativeKeptAsHeading') : entry.as === 'reference' ? t('nativeKeptAsReference') : entry.as === 'work' ? t('nativeKeptAsWork') : entry.as === 'prose' ? t('nativeKeptAsProse') : fill(t('nativeLeftOut'), { reason: t(`nativeReason_${entry.reason}`) })}</strong>
              <span>{entry.note}</span>
              {isOpen && <div><button type="button" className="project-button" onClick={() => setReview(withoutEntry(review, 'classifications', entry.id))}>{t('nativeRemove')}</button></div>}
            </li>)}
            {review.pages.map(entry => <li key={entry.id}>
              <strong>{fill(t('nativePageDecided'), { n: entry.page, decision: t(`nativePage_${entry.decision}`) })}</strong><span>{entry.note}</span>
              {isOpen && <div><button type="button" className="project-button" onClick={() => setReview(withoutEntry(review, 'pages', entry.id))}>{t('nativeRemove')}</button></div>}
            </li>)}
            {(review.figures??[]).map(entry=><li key={entry.id}>
              <strong>{entry.caption}</strong><span>{entry.note}</span>
              {isOpen&&<div><button type="button" className="project-button" onClick={()=>setReview(withoutEntry(review,'figures',entry.id))}>{t('nativeRemove')}</button></div>}
            </li>)}
          </ul>
        </section>
      )}
      <NativeFigures figures={doc.figures??[]} t={t}/>
    </FormDialog>
    {sourceTools&&<SourceReadingsDialog key={answer.document_sha256} base={answer}
      onClose={()=>{setSourceTools(false);void load().catch(reason=>setError(say(reason,t)));}}
      onSaved={()=>{setSourceTools(false);void load().catch(reason=>setError(say(reason,t)));}}/>}
  </>);
}

function Problems({ items, doc, t, sizeName, onPick }: {
  items: Diagnostic[]; doc: NonNullable<DocumentAnswer['document']>; t: Translate; sizeName: (at: number) => string; onPick: (target: Selected) => void;
}) {
  const sized = (item: Diagnostic) => item.size !== undefined && doc.sizes.labels.length > 1;
  const index = nodes(doc);
  return (
    <ul className="native-problems">
      {items.map(item => {
        const values = { ...(item.values ?? {}), page: item.page ?? '' } as Record<string, string | number>;
        const target = item.node ? { node: item.node, size: item.size } : item.page ? { page: item.page } : null;
        const text = `${fill(t(`nativeCode_${item.code}`), values)}${sized(item) ? ` (${sizeName(item.size!)})` : ''}`;
        const context = diagnosticContext(doc, item, index);
        const location = [context.page ? fill(t('readerSourcePage'), { n: context.page }) : '', context.section].filter(Boolean).join(' · ');
        return (
          <li key={item.id} data-code={item.code} data-severity={item.severity}>
            {target ? <button type="button" className="native-link native-review-passage" onClick={() => onPick(target)}>
              {location && <span className="project-hint">{location}</span>}
              {context.excerpt && <strong data-native-passage-excerpt>{context.excerpt}</strong>}
              {item.code !== 'unresolved_text' && <span>{text}</span>}
              <span className="native-review-action">{t(context.excerpt ? 'nativeEditPassage' : 'nativeOpenSource')}</span>
            </button> : <span>{text}</span>}
          </li>
        );
      })}
    </ul>
  );
}

function SourcePane({ draftId, doc, page, regions, highlight, kind, seen, t, onPage,active }: {
  draftId: string; doc: NonNullable<DocumentAnswer['document']>; page: number; regions: NonNullable<DocumentAnswer['document']>['source']['regions'];
  highlight: Map<string, [number, number][]>; kind: 'pdf' | 'text'; seen: Set<number>; t: Translate; onPage: (page: number) => void;
  active:boolean;
}) {
  const [picture, setPicture] = useState<string | null | 'none'>(null);
  const pane=useRef<HTMLElement>(null);
  const pageView=useRef(false);
  const [zoom,setZoom]=useState(false);
  const selection=JSON.stringify([...highlight]);
  const showSelection=()=>{
    const container=pane.current,mark=container?.querySelector('mark');
    if(container&&mark){const caption=container.querySelector('figcaption');container.scrollTop+=mark.getBoundingClientRect().top-container.getBoundingClientRect().top-(caption?.getBoundingClientRect().height??0)-12;}
  };
  const total = doc.source.pages.length;
  useEffect(() => {
    if (kind !== 'pdf') return;
    let current = true, address = '';
    setPicture(null);
    draftPicture(draftId, page).then(({ data }) => {
      address = URL.createObjectURL(data);
      if (current) setPicture(address); else URL.revokeObjectURL(address);
    }, () => { if (current) setPicture('none'); });
    return () => { current = false; if (address) URL.revokeObjectURL(address); };
  }, [draftId, kind, page]);
  useEffect(() => {
    pageView.current=false;setZoom(false);if(pane.current)pane.current.scrollTop=0;showSelection();
  }, [selection,page]);
  useEffect(()=>{if(!pageView.current)showSelection()},[picture]);
  useEffect(()=>{if(active){pageView.current=false;showSelection()}},[active]);
  return (
    <figure ref={pane} className="extract-original native-source">
      <figcaption>
        {t('extractOriginal')}
        {total > 1 && <select value={page} onChange={event => onPage(Number(event.target.value))} aria-label={t('extractGoTo')}>
          {doc.source.pages.map(item => <option key={item.number} value={item.number}>
            {fill(t('extractPage'), { n: item.number, total })}{seen.has(item.number) ? '' : ` · ${t('nativeNotSeen')}`}</option>)}
        </select>}
        {picture&&picture!=='none'&&<button type="button" className="project-button" data-native-original-page onClick={()=>{pageView.current=true;pane.current?.scrollTo({top:0})}}>{t('nativeSourcePage')}</button>}
        {highlight.size>0&&<button type="button" className="project-button" data-native-original-text onClick={()=>{pageView.current=false;showSelection()}}>{t('nativeSourceText')}</button>}
      </figcaption>
      {kind === 'pdf' && (picture && picture !== 'none' ? <button type="button" className="native-source-image" aria-label={t('nativeSourceZoom')} aria-pressed={zoom} style={{width:zoom?'180%':'100%'}} onClick={()=>{pageView.current=true;setZoom(value=>!value)}}><img src={picture} alt={fill(t('extractPage'), { n: page, total })} /></button>
        : picture === 'none' ? <p className="project-hint">{t('extractNoPicture')}</p> : <p role="status">{t('loading')}</p>)}
      <ol className="extract-regions">
        {regions.map(region => (
          <li key={region.id} data-kind={region.kind} data-region={region.id}>
            <p>{marked(region.text, highlight.get(region.id) ?? []).map((run, at) => run.marked ? <mark key={at}>{run.text}</mark> : <span key={at}>{run.text}</span>)}</p>
          </li>
        ))}
      </ol>
    </figure>
  );
}

function rowName(node: Node, t: Translate): string {
  const unit = node.unit === 'round' ? t('nativeRound') : t('nativeRow');
  const range = node.from === node.to ? `${node.from}` : `${node.from}–${node.to}`;
  return `${unit} ${range}${node.side ? ` (${node.side.toUpperCase()})` : ''}`;
}

function Outline({ sections, selected, pending, size, t, onPick }: { sections: Section[]; selected?: string; pending:Set<string>; size: number; t: Translate; onPick: (id: string) => void }) {
  return (
    <ol className="native-sections">
      {sections.filter(section => section.items.length || section.title).map(section => (
        <li key={section.id}>
          {section.title && <h5>{section.title}</h5>}
          <ol className="native-items">
            {section.items.map(node => {
              const stated = countFor(node.corrected_stated ?? node.stated, size);
              const computed = Array.isArray(node.computed) ? node.computed[node.computed.length > 1 ? size : 0] ?? null : null;
              const differs = stated !== null && computed !== null && stated !== computed;
              return (
                <li key={node.id} data-type={node.type} data-selected={selected === node.id || undefined} data-differs={differs || undefined}>
                  <button type="button" className="native-item" onClick={() => onPick(node.id)} aria-pressed={selected === node.id}>
                    <span className="native-item-kind">
                      {node.label || (node.type === 'row' ? rowName(node, t) : node.type === 'meta' ? t(`nativeField_${node.field}`) : t(`nativeType_${node.type}`))}
                    </span>
                    {node.text !== undefined && <span className="native-item-text">{node.text}</span>}
                    {node.type === 'sizes' && <span className="native-item-text">{(node.labels as string[]).join(' · ')}</span>}
                    {(node.type === 'row' || node.type === 'setup') && (
                      <span className="native-counts">
                        {fill(t('nativeStated'), { n: stated ?? '?' })} · {fill(t('nativeComputed'), { n: computed ?? '?' })}
                        {node.correction && ` · ${t('nativeCorrected')}`}
                      </span>
                    )}
                    {node.type === 'prose' && <span className="project-badge">{t(`nativeProse_${node.status}`)}</span>}
                    {pending.has(node.id)&&<span className="project-badge" data-native-field-pending>{t('nativePendingEdit')}</span>}
                  </button>
                </li>
              );
            })}
          </ol>
        </li>
      ))}
    </ol>
  );
}

/** The decisions about what is selected: a corrected statement, a passage kept as written or left out, a page decision. Each with its reason. */
function Decide({ doc, review, selected, t, onChange,draftId,fields,onFields,onApplied,onReset,onFocusSource,onShape,shapeDisabled,guided=false }: {
  doc: NonNullable<DocumentAnswer['document']>; review: Review; selected: Selected; t: Translate; onChange: (review: Review) => void;draftId:string;
  fields?:NativeFields;onFields:(fields:NativeFields,base:NativeFields)=>void;
  onApplied:(fields:NativeFields,base:NativeFields,used:(keyof NativeFields)[])=>void;onReset:()=>void;
  onFocusSource:()=>void;
  onShape:(work:()=>Promise<CardChange>)=>void;shapeDisabled:boolean;
  guided?:boolean;
}) {
  const fieldId=useId();
  const textField=useRef<HTMLTextAreaElement>(null);
  const [splitAt,setSplitAt]=useState(0);
  const [action,setAction]=useState('edit');
  const index = useMemo(() => nodes(doc), [doc]);
  const found = selected.node ? index.get(selected.node) : null;
  const top = found?.top as Node | undefined;
  const statement = top && top.id.split(':').length === 3 ? statementOf(doc, top.id) : null;
  const existing = statement ? review.corrections.find(entry => entry.target === statement.target) : undefined;
  const annotation=selected.node?review.classifications.find(entry=>entry.target===selected.node||entry.span&&statement&&entry.target===`prose:${statement.region.id}:${statement.start}`):undefined;
  const pageEntry=selected.page?review.pages.filter(entry=>entry.page===selected.page).at(-1):undefined;
  const base:NativeFields={text:existing?.text??statement?.text??'',reason:existing?.reason??'',note:annotation?.note??pageEntry?.note??'',
    leaveOut:annotation?.as==='excluded'?annotation.reason??'':'',decision:pageEntry?.decision??'',label:annotation?.label??''};
  const value=fields??base;
  const {text,reason,note,leaveOut,decision,label}=value;
  const setText=(text:string)=>onFields({...value,text},base);
  const setReason=(reason:string)=>onFields({...value,reason},base);
  const setNote=(note:string)=>onFields({...value,note},base);
  const setLeaveOut=(leaveOut:string)=>onFields({...value,leaveOut},base);
  const setDecision=(decision:string)=>onFields({...value,decision},base);
  const setLabel=(label:string)=>onFields({...value,label},base);
  const passage = found && (found.node.type === 'prose' || found.node.type === 'unknown' || found.node.type === 'work' || found.node.type === 'reference') ? found.node : null;
  const pageInfo = selected.page ? doc.source.pages.find(item => item.number === selected.page) : null;
  const cardOrder=review.classifications.filter(entry=>entry.span&&annotation?.span&&entry.target.split(':')[1]===annotation.target.split(':')[1]).sort((a,b)=>a.span![0]-b.span![0]);
  const followingCard=annotation?.span?cardOrder[cardOrder.findIndex(entry=>entry.target===annotation.target)+1]:undefined;

  const correct = async () => {
    if (!statement) return;
    onChange(withEntry(review, { kind: 'corrections', entry: { id: existing?.id ?? fresh(review), target: statement.target,
      target_sha256: await sha256(statement.text), text: text.trim(), reason: reason.trim() } }));
    onApplied(value,{...base,text:text.trim(),reason:reason.trim()},['text','reason']);
  };
  const classify = async (as: 'prose' | 'excluded' | 'work' | 'reference' | 'heading', explain=note.trim()) => {
    if (!passage) return;
    if(annotation?.span&&!['work','heading'].includes(as))return;
    onChange(withEntry(review, { kind: 'classifications', entry: { id: annotation?.span?annotation.id:fresh(review), target: passage.id,
      target_sha256:annotation?.span?annotation.target_sha256:await sha256(passage.text ?? ''),
      ...(annotation?.span?{span:annotation.span,label:annotation.label}:{}),
      as, reason: as === 'excluded' ? leaveOut as typeof EXCLUSION_REASONS[number] : null, note: explain } }));
    onApplied(value,{...base,note:note.trim(),leaveOut:as==='excluded'?leaveOut:''},['note','leaveOut']);
  };
  const decidePage = () => {
    if (!pageInfo || !decision) return;
    onChange(withEntry(review, { kind: 'pages', entry: { id: fresh(review), page: pageInfo.number, decision: decision as typeof PAGE_DECISIONS[number], note: note.trim() } }));
    onApplied(value,{...base,note:note.trim(),decision},['note','decision']);
  };

  if(guided)return <section className="native-decide" tabIndex={-1} aria-labelledby="native-decide" onFocusCapture={onFocusSource} data-guided-action={pageInfo?'page':action}>
    <h3 id="native-decide">{t(pageInfo?'nativeGuidedPage':'nativeGuidedPassage')}</h3>
    {!pageInfo&&<label className="project-field"><span>{t('nativeGuidedAction')}</span><select value={action} onChange={event=>setAction(event.target.value)}>
      <option value="edit">{t('nativeGuidedEdit')}</option>
      {statement&&top&&!['sizes','meta'].includes(String(top.type))&&!annotation?.span&&<option value="step">{t('nativeGuidedStep')}</option>}
      {passage&&!annotation?.span&&<><option value="reference">{t('nativeGuidedReference')}</option>
        {passage.heading_candidate===true&&<option value="heading">{t('nativeGuidedHeading')}</option>}
        <option value="omit">{t('nativeGuidedOmit')}</option></>}
    </select></label>}
    {!pageInfo&&action==='edit'&&statement&&<>
      <label className="project-field"><span>{t('nativeCorrectText')}</span><textarea rows={5} value={text} maxLength={review.profile==='source-cards/1'?8000:2000} onChange={event=>setText(event.target.value)}/></label>
      {review.profile!=='source-cards/1'&&<label className="project-field"><span>{t('nativeReasonWhy')}</span><input value={reason} maxLength={500} onChange={event=>setReason(event.target.value)}/></label>}
      <button type="button" className="project-button" disabled={!text.trim()||text.trim()===statement.text||review.profile!=='source-cards/1'&&!reason.trim()} onClick={()=>void correct()}>{t('nativeGuidedSave')}</button>
    </>}
    {!pageInfo&&action==='step'&&statement&&top&&<><p>{t('nativeGuidedStepHint')}</p><button type="button" className="project-button" disabled={shapeDisabled||!!existing} onClick={()=>onShape(()=>makeSourceCard(doc,review,top.id,t('nativeCardsReviewNote')))}>{t('nativeGuidedStep')}</button></>}
    {!pageInfo&&['reference','heading'].includes(action)&&<button type="button" className="project-button" disabled={shapeDisabled} onClick={()=>void classify(action as 'reference'|'heading',t('nativeGuidedDecision'))}>{t(action==='reference'?'nativeGuidedReference':'nativeGuidedHeading')}</button>}
    {!pageInfo&&action==='omit'&&<><label className="project-field"><span>{t('nativeLeaveOutWhy')}</span><select value={leaveOut} onChange={event=>setLeaveOut(event.target.value)}><option value="">{t('nativeChoose')}</option>{EXCLUSION_REASONS.map(value=><option key={value} value={value}>{t(`nativeReason_${value}`)}</option>)}</select></label>
      <button type="button" className="project-button" disabled={!leaveOut} onClick={()=>void classify('excluded',t('nativeGuidedDecision'))}>{t('nativeGuidedOmit')}</button></>}
    {pageInfo&&<><p>{t('nativeGuidedPageHint')}</p><label className="project-field"><span>{t('nativeGuidedPage')}</span><select value={decision} onChange={event=>setDecision(event.target.value)}><option value="">{t('nativeChoose')}</option>{PAGE_DECISIONS.map(value=><option key={value} value={value}>{t(`nativePage_${value}`)}</option>)}</select></label>
      <label className="project-field"><span>{t('nativeNote')}</span><input value={note} maxLength={500} onChange={event=>setNote(event.target.value)}/></label>
      <button type="button" className="project-button" disabled={!decision||!note.trim()} onClick={decidePage}>{t('nativeGuidedSave')}</button></>}
    {fields&&<button type="button" className="project-button" onClick={onReset}>{t('nativeUndoTyping')}</button>}
  </section>;

  return (
    <section className="native-decide" tabIndex={-1} aria-labelledby="native-decide" onFocusCapture={onFocusSource}>
      <h3 id="native-decide">{t('nativeDecide')}</h3>
      {fields&&<button type="button" className="project-button" onClick={onReset}>{t('nativeUndoTyping')}</button>}
      {(review.profile==='source-cards/1'||review.profile==='community-en/12')&&statement&&top?.type&&!['sizes','meta'].includes(top.type)&&<div className="native-form" data-native-card-tools>
        {annotation?.span&&<><h4>{t('nativeCardsMode')}</h4>
          <p className="project-hint">{t('nativeCardsSaveHint')}</p></>}
        {annotation?.span?<>
          <label className="project-field"><span>{t('nativeCardsLabel')}</span><input value={label} maxLength={120} onChange={event=>setLabel(event.target.value)}/></label>
          <button type="button" className="project-button" disabled={label===(annotation.label??'')} onClick={()=>{
            onChange(withEntry(review,{kind:'classifications',entry:{...annotation,label:label.trim()||null}}));
            onApplied(value,{...base,label:label.trim()},['label']);
          }}>{t('nativeCardsLabelUse')}</button>
          <button type="button" className="project-button" disabled={shapeDisabled||!!existing||splitAt<=0||splitAt>=Array.from(text).length}
            onClick={()=>onShape(()=>splitSourceCard(doc,review,annotation.target,splitAt))}>{t('nativeCardsSplit')}</button>
          <button type="button" className="project-button" disabled={shapeDisabled||!!existing||!followingCard||!['card','work'].includes(followingCard.as)}
            onClick={()=>onShape(()=>joinSourceCards(doc,review,annotation.target))}>{t('nativeCardsJoin')}</button>
        </>:<button type="button" className="project-button" disabled={shapeDisabled||!!existing}
          onClick={()=>onShape(()=>makeSourceCard(doc,review,top.id,t('nativeCardsReviewNote')))}>{t('nativeCardsMake')}</button>}
        {(shapeDisabled||existing)&&<p className="project-hint">{t('nativeCardsError_original')}</p>}
      </div>}
      {statement && (
        <div className="native-form">
          <div className="project-field">
            <label htmlFor={`${fieldId}-text`}>{t('nativeCorrectText')}</label>
            <textarea ref={textField} id={`${fieldId}-text`} aria-describedby={review.profile==='source-cards/1'?undefined:`${fieldId}-original`} value={text} maxLength={review.profile==='source-cards/1'?8000:2000} rows={3}
              onSelect={event=>setSplitAt(Array.from(event.currentTarget.value.slice(0,event.currentTarget.selectionStart)).length)} onChange={event => setText(event.target.value)} />
            {review.profile!=='source-cards/1'&&<small id={`${fieldId}-original`}>{fill(t('nativeOriginal'), { text: statement.text })}</small>}
          </div>
          <label className="project-field">
            <span>{review.profile==='source-cards/1'?`${t('nativeNote')} (${t('notesOptional')})`:t('nativeReasonWhy')}</span>
            <input value={reason} maxLength={500} onChange={event => setReason(event.target.value)} />
          </label>
          <button type="button" className="project-button" disabled={!text.trim() || review.profile!=='source-cards/1'&&!reason.trim() || text.trim() === statement.text}
            onClick={() => void correct()}>{t('nativeCorrect')}</button>
        </div>
      )}
      {passage && (!annotation?.span||annotation.as==='card') && (
        <div className="native-form">
          <label className="project-field">
            <span>{t('nativeNote')}</span>
            <input value={note} maxLength={500} onChange={event => setNote(event.target.value)} />
          </label>
          {!annotation?.span&&<button type="button" className="project-button" disabled={!note.trim()} onClick={() => void classify('prose')}>{t('nativeKeepProse')}</button>}
          {(review.profile === 'community-en/7' || review.profile === 'community-en/8' || review.profile === 'community-en/9' || (review.profile === 'community-en/10' || review.profile === 'community-en/11' || review.profile === 'community-en/12' || review.profile === 'source-cards/1')) && <>
            <p className="project-note">{t('nativeWorkHelp')}</p>
            <button type="button" className="project-button" disabled={!note.trim()} onClick={() => void classify('work')}>{t('nativeKeepWork')}</button>
          </>}
          {!annotation?.span&&(review.profile === 'community-en/8' || review.profile === 'community-en/9' || (review.profile === 'community-en/10' || review.profile === 'community-en/11' || review.profile === 'community-en/12' || review.profile === 'source-cards/1')) && (passage.type === 'prose' || passage.type === 'reference') && <>
            <p className="project-note">{t('nativeReferenceHelp')}</p>
            <button type="button" className="project-button" disabled={!note.trim()} onClick={() => void classify('reference')} data-native-keep-reference>{t('nativeKeepReference')}</button>
          </>}
          {(review.profile === 'community-en/9' || (review.profile === 'community-en/10' || review.profile === 'community-en/11' || review.profile === 'community-en/12' || review.profile === 'source-cards/1')) && passage.heading_candidate === true && <>
            <p className="project-note">{t('nativeHeadingHelp')}</p>
            <button type="button" className="project-button" disabled={!note.trim()} onClick={() => void classify('heading')} data-native-keep-heading>{t('nativeKeepHeading')}</button>
          </>}
          {!annotation?.span&&<><label className="project-field">
            <span>{t('nativeLeaveOutWhy')}</span>
            <select value={leaveOut} onChange={event => setLeaveOut(event.target.value)}>
              <option value="">{t('nativeChoose')}</option>
              {EXCLUSION_REASONS.map(value => <option key={value} value={value}>{t(`nativeReason_${value}`)}</option>)}
            </select>
          </label>
          <button type="button" className="project-button" disabled={!note.trim() || !leaveOut} onClick={() => void classify('excluded')}>{t('nativeLeaveOut')}</button></>}
        </div>
      )}
      {pageInfo && (
        <div className="native-form">
          <label className="project-field">
            <span>{fill(t('nativePageDecision'), { n: pageInfo.number })}</span>
            <select value={decision} onChange={event => setDecision(event.target.value)}>
              <option value="">{t('nativeChoose')}</option>
              {[...PAGE_DECISIONS,...((review.profile==='community-en/10'||review.profile==='community-en/11'||review.profile==='community-en/12'||review.profile==='source-cards/1')?( ['graphics_schematic'] as const):[])].map(value => <option key={value} value={value}
                disabled={value==='graphics_schematic'&&!(review.figures??[]).some(f=>f.page===pageInfo.number)}>{t(`nativePage_${value}`)}</option>)}
            </select>
          </label>
          <label className="project-field">
            <span>{t('nativeNote')}</span>
            <input value={note} maxLength={500} onChange={event => setNote(event.target.value)} />
          </label>
          <button type="button" className="project-button" disabled={!decision || !note.trim()} onClick={decidePage}>{t('nativeDecidePage')}</button>
        </div>
      )}
      {pageInfo&&(review.profile==='community-en/10'||review.profile==='community-en/11'||review.profile==='community-en/12'||review.profile==='source-cards/1')&&doc.source.kind==='pdf'&&<NativeFigurePicker key={pageInfo.number} draft={draftId} page={pageInfo.number}
        fileSha={doc.source.file_sha256} review={review} t={t} onChange={onChange}/>}
      {!statement && !passage && !pageInfo && <p className="project-hint">{t('nativeNothingToDecide')}</p>}
    </section>
  );
}
