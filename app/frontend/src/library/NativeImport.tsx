/** One local import flow, ending in the native reader. Originals stay a separate comparison choice. */
import { useEffect, useRef, useState } from 'react';
import { ApiError, fetchFile, listRevisions, newId, request } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { isCurrent } from '../offline/visit.ts';
import NativeReader, { readApproved, startPlace } from '../projects/NativeReader.tsx';
import type { NativeIndex } from '../projects/nativeNav.ts';
import type { NativePlace, RevisionSummary } from '../projects/types.ts';
import NewProjectDialog from '../projects/NewProjectDialog.tsx';
import ProjectChooser from '../projects/ProjectChooser.tsx';
import { fill } from '../projects/text.ts';
import { DraftReview } from './NativeDraftDialog.tsx';
import { loadDraft, type Approved, type Craft, type Terms } from './native.ts';
import { chooseConversion, finishConversion, getConversion, startConversion, stopConversion, stopImportHelp, resumeAuthored, type Conversion } from './conversion.ts';
import ChartView from './ChartView.tsx';
import { acceptsConversion } from './conversionState.ts';
import ConsentDialog from '../ai-import/ConsentDialog.tsx';
import SuggestionDialog from '../ai-import/SuggestionDialog.tsx';
import {receiptKey,storedReceipt,rememberReceipt} from '../ai-import/receipt.ts';
import ExtractionDialog from './ExtractionDialog.tsx';

// Viewer refreshes may remount this panel. Opening once belongs to the visit,
// so a refresh cannot reopen an editor the person closed or cover another tool.
const openedReviews=new WeakMap<object,Set<string>>();
function openedFor(visit:object){
  let seen=openedReviews.get(visit);
  if(!seen){seen=new Set();openedReviews.set(visit,seen);}
  return seen;
}

export default function NativeImport({ recipe, initial, onRun, onCharts, onOpenProject, reading = false }: {
  recipe: { id: string; title: string; file_type: string; authoring_id?:string }; initial: Conversion; onRun: (run: Conversion) => void;
  onCharts: () => void; onOpenProject?: (id: string) => void;
  /** While reading, a draft waiting to be looked at stays where it is: it is opened by its own button, never by itself. */
  reading?: boolean;
}) {
  const { t, visit, branding } = useApp();
  const [run, setRun] = useState(initial);
  const [reviewing, setReviewing] = useState(false);
  const [assisting,setAssisting]=useState(false);
  const [ocrHelp,setOcrHelp]=useState(false),[showSuggestions,setShowSuggestions]=useState(false);
  const [nextPart,setNextPart]=useState(1),[aiDraft,setAiDraft]=useState<string|null>(null);
  const helpKey=receiptKey(visit,recipe.id,run.extraction_id);
  const readHelp=()=>({key:helpKey,...(storedReceipt(helpKey)??{id:null,draft:null})});
  const [helpReceipt,setHelpReceipt]=useState(readHelp);
  useEffect(()=>setHelpReceipt(readHelp()),[helpKey]);
  const attempt=helpReceipt.key===helpKey?helpReceipt.id:null;
  const [craft, setCraft] = useState<Craft | null>(null);
  const [terms, setTerms] = useState<Terms>('unknown');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [pendingRevision, setPendingRevision] = useState<string | null>(null);
  const operations = useRef(new Map<string,string>());
  const reviewTurn=useRef(0);
  const operation = (key:string) => operations.current.get(key) ?? operations.current.set(key,newId()).get(key)!;
  const current = useRef(true);
  const reviewingNow = useRef(reviewing); reviewingNow.current = reviewing;
  const runNow = useRef(run);
  const accept = (value: Conversion) => {
    if (!acceptsConversion(runNow.current, value)) return;
    runNow.current = value; setRun(value); onRun(value);
  };
  useEffect(() => {
    current.current = true;
    let alive = true;
    const refresh = () => getConversion(recipe.id).then(({ run: value }) => {
      if (alive && isCurrent(visit) && value && (!reviewingNow.current || value.id === runNow.current.id)) accept(value);
    }).catch(() => { /* the explicit action reports a connection problem; an old visit never lands here */ });
    void refresh();
    const timer = setInterval(refresh, 1500);
    return () => { alive = false; current.current = false; clearInterval(timer); };
  }, [recipe.id, visit]);
  const act = async (work: () => Promise<{ run: Conversion }>) => {
    setBusy(true); setError('');
    try {
      const answer = await work();
      if (current.current && isCurrent(visit)) accept(answer.run);
    } catch {
      if (current.current && isCurrent(visit)) setError(t('nativeImportFailed'));
    } finally { if (current.current && isCurrent(visit)) setBusy(false); }
  };
  const finish = async (revision: string) => {
    setPendingRevision(revision);
    await act(() => finishConversion(recipe.id, run, revision));
    if (current.current && isCurrent(visit)) setReviewing(false);
  };
  const review = async () => {
    if (!run.draft_id) return;
    const ticket=++reviewTurn.current;
    setError('');
    try {
      const draft = await loadDraft(run.draft_id);
      if (!current.current || !isCurrent(visit) || ticket!==reviewTurn.current) return;
      if (draft.status === 'approved' && draft.approved_revision_id) await finish(draft.approved_revision_id);
      else setReviewing(true);
    } catch { if (current.current && isCurrent(visit)) setError(t('nativeImportFailed')); }
  };
  const working = ['queued','extracting','reading'].includes(run.state);
  const autoHelp=run.assistance&&['waiting','preparing','sending'].includes(run.assistance.state);
  const opened=openedFor(visit);
  useEffect(()=>{
    if(!reading&&run.state==='review'&&run.draft_id&&!opened.has(run.id)&&!assisting&&!ocrHelp&&!showSuggestions){
      opened.add(run.id);void review();
    }
  },[reading,run.id,run.state,run.draft_id,opened,assisting,ocrHelp,showSuggestions]);
  const help=<>
    {!working&&<details className="iw-details" data-import-help>
      <summary>{t('importAdvancedTools')}</summary><p className="project-hint">{t('importAdvancedHint')}</p>
      {branding.features?.ai&&run.extraction_id&&<>
        {attempt&&<button type="button" className="project-button" data-ai-resume onClick={()=>{reviewTurn.current++;setShowSuggestions(true);}}>{t('importAiResume')}</button>}
        <button type="button" className="project-button" data-ai-assist-more onClick={()=>{reviewTurn.current++;setNextPart(1);setAiDraft(run.draft_id);setAssisting(true);}}>{t('importAiStartHelp')}</button>
        <p className="project-hint">{t('importAiSeparateDraft')}</p>
      </>}
      {['pdf','images'].includes(recipe.file_type)&&<button type="button" className="project-button" data-import-ocr onClick={()=>{reviewTurn.current++;setOcrHelp(true);}}>{t('importOcrHelp')}</button>}
    </details>}
    {assisting&&run.extraction_id&&<ConsentDialog recipe={recipe.id} extraction={run.extraction_id} craft={run.settings.craft} terms={run.settings.terminology} targetDraft={aiDraft} firstPassage={nextPart} onClose={()=>setAssisting(false)}
      onStarted={(receipt,draft)=>{if(isCurrent(visit)){rememberReceipt(helpKey,receipt.id,draft??null);setHelpReceipt({key:helpKey,id:receipt.id,draft:draft??null});}}}
      onApproved={approved=>{void finish(approved.revision.id);}}/>}
  </>;
  if(ocrHelp)return <ExtractionDialog recipe={recipe} onClose={()=>setOcrHelp(false)} onOpenProject={onOpenProject}
    onApproved={approved=>{setOcrHelp(false);void finish(approved.revision.id);}}/>;
  if(showSuggestions&&attempt)return <SuggestionDialog attempt={attempt} targetDraft={helpReceipt.key===helpKey?helpReceipt.draft:null} onClose={()=>setShowSuggestions(false)}
    onNext={(next,draft)=>{setNextPart(next);setAiDraft(draft??null);setShowSuggestions(false);setAssisting(true);}}
    onApproved={approved=>{void finish(approved.revision.id);}}/>;
  if (reviewing && run.draft_id) return <DraftReview id={run.draft_id} recipe={recipe} t={t}
    onBack={() => {reviewTurn.current++;setReviewing(false);}} onClose={() => {reviewTurn.current++;setReviewing(false);}} onOpenProject={onOpenProject}
    onApproved={(approved: Approved) => { void finish(approved.revision.id); }} />;
  if (run.state === 'approved' && run.approved_revision_id) return <><NativeResult recipe={recipe} revisionId={run.approved_revision_id} onOpenProject={onOpenProject} />{help}</>;

  return <section className="native-reader" data-native-import={run.state}>
    <h2>{t('nativeImportTitle')}</h2>
    <p role="status">{t(working ? autoHelp&&run.state==='reading'?'importAutoWorking':'nativeImportReading' : run.state === 'review' ? 'nativeImportReady'
      : run.state === 'choices' ? 'nativeImportChoose' : run.state === 'needs_source'
        ? run.failure_code === 'needs_ocr' ? 'nativeImportNeedsOcr' : 'nativeImportNeedsSource' : 'nativeImportStopped')}</p>
    <p className="project-hint">{t('nativeImportHow')}</p>
    {working&&autoHelp&&<div data-import-auto-help><p className="project-hint">{t('importAutoWorkingHint')}</p>
      <button type="button" className="project-button" disabled={busy} data-import-manual onClick={()=>void act(()=>stopImportHelp(recipe.id,run))}>{t('importAutoManual')}</button></div>}
    {run.assistance?.state==='failed'&&<p className="project-note" data-import-ai-unavailable>{t('importAutoFailed')}</p>}
    {run.state === 'choices' && <fieldset className="shared-choices"><legend>{t('nativeImportCraft')}</legend>
      {(['knitting','crochet'] as const).map(value => <label key={value} className="project-check"><input type="radio" name="import-craft" checked={craft===value} onChange={() => setCraft(value)} />{t(`nativeCraft_${value}`)}</label>)}
      <label className="project-field"><span>{t('nativeImportTerms')}</span><select value={terms} onChange={event=>setTerms(event.target.value as Terms)}>
        {(['unknown','us','uk'] as const).map(value=><option key={value} value={value}>{t(`nativeTerms_${value}`)}</option>)}
      </select></label>
      <p className="project-hint">{t('nativeImportLanguage')}</p>
      <button type="button" className="project-button" disabled={busy || !craft} onClick={()=>{ if(craft)void act(()=>chooseConversion(recipe.id,operation(`choose:${run.id}:${run.version}:${craft}:${terms}`),run,{craft,terminology:terms,language:'en'})); }}>{t('nativeImportContinue')}</button>
    </fieldset>}
    {run.state === 'review' && <div data-import-start-choices>
      <button type="button" className="project-button" disabled={busy} data-review-import onClick={()=>void review()}>{t('nativeImportReview')}</button>
    </div>}
    {help}
    {run.state === 'needs_source' && <button type="button" className="project-button" onClick={onCharts}>{t('nativeImportCharts')}</button>}
    {!working && !['review','choices'].includes(run.state) && <button type="button" className="project-button" disabled={busy} onClick={()=>void act(()=>recipe.authoring_id?resumeAuthored(recipe.id,recipe.authoring_id,operation(`author-retry:${run.id}`)):startConversion(recipe.id,operation(`start:${run.id}`)))}>{t('nativeImportRetry')}</button>}
    {['queued','extracting','reading','review','choices'].includes(run.state) && <button type="button" className="project-button" disabled={busy} onClick={()=>void act(()=>stopConversion(recipe.id,operation(`stop:${run.id}`),run))}>{t('nativeImportStop')}</button>}
    {pendingRevision && error && <button type="button" className="project-button" disabled={busy} onClick={()=>void finish(pendingRevision)}>{t('nativeImportUse')}</button>}
    {error && <p role="alert">{error}</p>}
  </section>;
}

function NativeResult({ recipe, revisionId, onOpenProject }: { recipe: {id:string;title:string;file_type:string}; revisionId:string; onOpenProject?: (id:string)=>void }) {
  const { t, visit, language } = useApp();
  const [ready,setReady]=useState<{visit:typeof visit;revision:RevisionSummary;index:NativeIndex|null;place:NativePlace|null}|null>(null);
  const [failed,setFailed]=useState(false),[starting,setStarting]=useState(false),[choosing,setChoosing]=useState(false);
  useEffect(()=>{
    let current=true;setReady(null);setFailed(false);
    listRevisions(recipe.id).then(async answer=>{
      const revision=answer.revisions.find(item=>item.id===revisionId);
      if(!revision) throw new Error('native_not_found');
      let index:NativeIndex|null=null;
      if(revision.native?.sha256 && revision.native.size){
        const {data}=await fetchFile(`/recipes/${encodeURIComponent(recipe.id)}/revisions/${encodeURIComponent(revisionId)}/native`);
        index=await readApproved(await data.arrayBuffer(),revision.native.sha256,revision.native.size);
      }
      if(current&&isCurrent(visit))setReady({visit,revision,index,place:index?startPlace(index,'').place:null});
    }).catch(()=>{if(current&&isCurrent(visit))setFailed(true);});
    return()=>{current=false;};
  },[recipe.id,revisionId,visit]);
  const shown=ready?.visit===visit?ready:null;
  return <section className="native-reader" data-native-result>
    <h2>{t('nativeImportResult')}</h2>
    {failed?<p role="alert">{t('nativeImportFailed')}</p>:!shown?<p role="status">{t('loading')}</p>:<>
      <p className="project-hint">{fill(t('nativeImportVersion'),{n:shown.revision.number})}</p>
      {shown.index&&shown.place&&<NativeReader written={shown.revision.native} index={shown.index} place={shown.place} t={t} onPlace={place=>setReady(now=>now?.visit===visit?{...now,place}:now)} />}
      {Boolean(shown.revision.charts)&&<ChartView recipe={recipe.id} revision={shown.revision} t={t} language={language} />}
      {onOpenProject&&<button type="button" className="project-button project-button--main" data-import-project onClick={()=>setChoosing(true)}>{t('projectAddTitle')}</button>}
      {choosing&&<ProjectChooser pattern={recipe} revision={revisionId} onClose={()=>setChoosing(false)}
        onOpen={id=>{setChoosing(false);onOpenProject?.(id);}} onNew={()=>{setChoosing(false);setStarting(true);}} />}
      {starting&&<NewProjectDialog pattern={recipe} revision={revisionId} onClose={()=>setStarting(false)} onCreated={async project=>{
        // Only initialize a brand-new matching pin. A retry or another window may already have saved a place.
        if (project.revision.id === revisionId && shown.index && shown.place && project.position.revision === 0 && !project.position.native) {
          try { await request('PUT', `/projects/${encodeURIComponent(project.id)}/position`, {base_revision: 0, native: {...shown.place, view: 'native'}}); }
          catch (reason) { if (!(reason instanceof ApiError && reason.code === 'stale')) throw reason; }
        }
        if(isCurrent(visit)){setStarting(false);onOpenProject?.(project.id);}
      }} />}
    </>}
  </section>;
}
