import {useEffect,useRef,useState} from 'react';
import {useApp} from '../projects/app.ts';
import {isCurrent} from '../offline/visit.ts';
import {newId} from '../projects/api.ts';
import {FormDialog} from '../stash/parts.tsx';
import {readDraft,type DocumentAnswer,type Approved} from '../library/native.ts';
import {DraftReview} from '../library/NativeDraftDialog.tsx';
import {errorText} from './errors.ts';
import * as api from './api.ts';

export default function SuggestionDialog({attempt,onClose,onApproved,targetDraft,onNext,onApplied}:{attempt:string;onClose:()=>void;onApproved?:(approved:Approved)=>void;targetDraft?:string|null;onNext?:(first:number,draft?:string)=>void;onApplied?:(draft:string)=>void}){
  const {t,visit}=useApp();const [value,setValue]=useState<api.AttemptResult|null>(null),[base,setBase]=useState<DocumentAnswer|null>(null);
  const [selected,setSelected]=useState<string[]>([]),[busy,setBusy]=useState(false),[error,setError]=useState(''),[review,setReview]=useState(false);
  const operation=useRef(newId()),alive=useRef(true);
  const appliedKey=useRef('');
  useEffect(()=>{let stopped=false;alive.current=true;
    const load=async()=>{try{const next=await api.attemptResult(attempt);if(stopped||!isCurrent(visit))return;setValue(next);
      if(next.result?.draft.version&&!base){const found=await readDraft(targetDraft??next.result.draft.id);if(!stopped&&isCurrent(visit))setBase(found);}
    }catch(problem){if(!stopped&&isCurrent(visit))setError(errorText(t,problem));}};
    void load();const timer=setInterval(()=>void load(),1500);return()=>{stopped=true;alive.current=false;clearInterval(timer);};
  },[attempt,visit,Boolean(base),targetDraft]);
  const result=value?.result,working=!value||['reserved','sending'].includes(value.attempt.state);
  const apply=async(targets=selected)=>{if(!base||!targets.length)return;setBusy(true);setError('');try{
    const key=JSON.stringify([base.version,base.document_sha256,[...targets].sort()]);
    if(appliedKey.current!==key){operation.current=newId();appliedKey.current=key;}
    const saved=await api.applySuggestions(attempt,base,targets,operation.current);
    if(alive.current&&isCurrent(visit)){setBase(await readDraft(saved.draft.id));setSelected([]);setReview(true);onApplied?.(saved.draft.id);}
  }catch(problem){if(alive.current&&isCurrent(visit))setError(errorText(t,problem));}finally{if(alive.current)setBusy(false);}};
  return <FormDialog t={t} title={t('importAiSuggestions')} wide busy={busy} error={error} onClose={onClose}
    action={!review&&result?.entries.length?t('importAiUseChosen'):undefined} disabled={!base||!selected.length} onSubmit={!review&&result?.entries.length?()=>void apply():undefined}>
    {review&&result&&base?<DraftReview id={base.draft.id} recipe={result.recipe} t={t} onBack={()=>setReview(false)} onClose={onClose}
      onApproved={onApproved?approved=>{onApproved(approved);onClose();}:undefined}/>:<div className="import-ai-content" data-ai-suggestions>
      <p>{t('importAiSuggestionsHint')}</p>
      {error&&<button type="button" className="project-button" onClick={()=>{setBase(null);setSelected([]);setError('');operation.current=newId();}}>{t('saveRetryNow')}</button>}
      {working?<><p role="status">{t('importAiWorking')}</p>{value&&<button type="button" className="project-button" onClick={()=>void api.cancelAttempt(attempt).then(row=>{if(isCurrent(visit))setValue({attempt:row,result:null});}).catch(problem=>setError(errorText(t,problem)))}>{t('importAiStopRequest')}</button>}</>:!result?<p role="status">{t(value?.attempt.state==='cancelled'?'importAiStopped':value?.attempt.failure_code==='provider_incomplete'?'importAiIncomplete':'importAiNoSuggestions')}</p>:<>
        <p>{t('importAiPassages')}: {result.passages.first}–{result.passages.last} / {result.passages.total}</p>
        {onNext&&result.passages.last<result.passages.total&&<><button type="button" className="project-button" disabled={busy||Boolean(selected.length)} onClick={()=>onNext(result.passages.last+1,base?.draft.id??result.draft.id)}>{t('importAiNextPart')}</button>
          {Boolean(selected.length)&&<p>{t('importAiNextPartChoices')}</p>}</>}
        {result.entries.length?<p>{t('importAiPartialSuggestions')} {result.entries.length} / {result.source_units}</p>:<p role="status" data-ai-no-changes>{t('importAiNoChanges')}</p>}
        {result.entries.length>0&&<button type="button" className="project-button project-button--main" data-ai-try-all disabled={!base||busy}
          onClick={()=>void apply(result.entries.map(item=>item.target))}>{t('importAiTryAll')}</button>}
        {base&&(base.draft.version>1||!result.entries.length)&&<button type="button" className="project-button" onClick={()=>setReview(true)}>{t('importAiOpenReview')}</button>}
        {result.entries.map(item=><article key={item.target} className="import-ai-card" data-ai-suggestion={item.target}>
          <h4>{t(item.placement==='heading'?'nativeKeepHeading':item.placement==='reference'?'nativeType_reference':item.placement==='details'?'importAiSuggestedDetails':item.placement==='interpreted'?'importAiInterpretedWork':item.placement==='manual'?'importAiManualStep':item.action==='rewrite'?'importAiSuggestedWording':'importAiKeepAsWritten')}</h4>
          {item.origin==='source_legend'&&<p data-ai-source-built>{t('importAiSourceBuilt')}</p>}
          <p>{t('importAiOriginalWording')} · {item.page}</p><p className="import-ai-source">{item.original}</p>
          {item.context&&<details><summary>{t('importAiInstructionContext')}</summary><p className="import-ai-source">{item.context}</p></details>}
          {(item.action==='rewrite'||item.action==='rewrite_work')&&<p className="import-ai-source">{item.text}</p>}
          {item.action==='rewrite_work'&&<p role="note" data-ai-interpreted-work>{t('importAiInterpretedUnchecked')}</p>}
          <p>{item.explanation}</p>{item.uncertainty&&<p role="note">{t('importAiUncertain')}: {item.uncertainty}</p>}
          <label className="import-ai-check"><input type="checkbox" checked={selected.includes(item.target)} onChange={event=>{setSelected(previous=>event.target.checked?[...previous,item.target]:previous.filter(x=>x!==item.target));operation.current=newId();}}/>{t('importAiChooseSuggestion')}</label>
        </article>)}
      </>}
    </div>}
  </FormDialog>;
}
