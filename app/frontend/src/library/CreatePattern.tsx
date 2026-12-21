import {useEffect,useRef,useState} from 'react';
import {useApp} from '../projects/app.ts';
import {ApiError,newId,request} from '../projects/api.ts';
import {isCurrent} from '../offline/visit.ts';
import {Field} from '../stash/parts.tsx';
import {explain} from './api.ts';
import './createPattern.css';

type Receipt={id:string;recipe_id:string;run:{id:string;state:string}|null};
type Section={title:string;text:string};
/** Own words become source-linked work cards. Creating never sends them to AI. */
export default function CreatePattern({onCreated,onTyped}:{onCreated:(id:string)=>void;onTyped:(dirty:boolean)=>void}){
 const {t,visit}=useApp();
 const [stage,setStage]=useState(0),[title,setTitle]=useState(''),[creator,setCreator]=useState(''),[description,setDescription]=useState('');
 const [craft,setCraft]=useState('crochet'),[terms,setTerms]=useState('us'),[sizes,setSizes]=useState(''),[materials,setMaterials]=useState(''),[hook,setHook]=useState(''),[gauge,setGauge]=useState('');
 const [sections,setSections]=useState<Section[]>([{title:'',text:''}]);
 const [receipt,setReceipt]=useState<Receipt|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const pending=useRef<unknown>(null),mounted=useRef(true),sending=useRef(false);
 const heading=useRef<HTMLHeadingElement>(null);
 useEffect(()=>{if(stage>0)heading.current?.focus();},[stage]);
 const dirty=Boolean(title||creator||description||materials||hook||gauge||sizes||sections.some(s=>s.title||s.text));
 useEffect(()=>{onTyped(dirty&&!receipt);return()=>onTyped(false);},[dirty,receipt,onTyped]);
 useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;};},[]);
 const current=()=>mounted.current&&isCurrent(visit);
 useEffect(()=>{
  if(!receipt||!receipt.run||!['queued','extracting','reading'].includes(receipt.run.state))return;
  let active=true;let timer:ReturnType<typeof setTimeout>;
  const poll=async()=>{
   try{const next=await request<Receipt>('GET',`/pattern-authoring/${encodeURIComponent(receipt.id)}`);if(active&&current()){setReceipt(next);setError('');timer=setTimeout(poll,1500);}}
   catch(reason){if(active&&current()){setError(explain(reason,t));timer=setTimeout(poll,4000);}}
  };
  timer=setTimeout(poll,500);return()=>{active=false;clearTimeout(timer);};
 },[receipt?.id,receipt?.run?.state,visit]);
 const submit=async(retry=false)=>{
  if(sending.current)return;sending.current=true;setBusy(true);setError('');
  if(!pending.current)pending.current={operation_id:newId(),title:title.trim(),description,craft,terminology:craft==='knitting'?'unknown':terms,
   sizes:sizes.split(',').map(s=>s.trim()).filter(Boolean),details:{designer:creator,materials,hook_sizes:hook,gauge},sections};
  try{const answer=await request<Receipt>('POST',retry&&receipt?`/pattern-authoring/${encodeURIComponent(receipt.id)}/retry`:'/pattern-authoring',retry?{operation_id:newId()}:pending.current,60000);if(current())setReceipt(answer);}
  catch(reason){if(current()){if(reason instanceof ApiError&&reason.status>=400&&reason.status<500)pending.current=null;setError(explain(reason,t));}}
  finally{sending.current=false;if(current())setBusy(false);}
 };
 const setSection=(i:number,field:keyof Section,value:string)=>setSections(items=>items.map((item,n)=>n===i?{...item,[field]:value}:item));
 const valid=stage===0?Boolean(title.trim()):stage===2?sections.every(s=>s.text.trim()):true;
 const frozen=busy||Boolean(pending.current);
 if(receipt)return <section className="create-pattern" data-author-created>
  <h3>{t(receipt.run?.state==='approved'?'authorReady':'authorSaved')}</h3>
  <p role="status">{t(receipt.run?.state==='approved'?'authorReadyHint':['queued','extracting','reading'].includes(receipt.run?.state??'')?'authorPreparing':'authorPaused')}</p>
  {error&&<p role="alert" className="project-error">{error}</p>}
  {receipt.run?.state!=='approved'&&!['queued','extracting','reading'].includes(receipt.run?.state??'')&&<button className="project-button" disabled={busy} onClick={()=>void submit(true)}>{t('saveRetryNow')}</button>}
  <button type="button" className="project-button project-button--main" onClick={()=>onCreated(receipt.recipe_id)}>{t('authorOpen')}</button>
 </section>;
 return <section className="create-pattern" data-author-stage={stage}>
  <ol className="create-pattern-stages" aria-label={t('authorTitle')}>{['authorAbout','authorSupplies','authorInstructions','authorPreview'].map((key,i)=><li key={key} aria-current={stage===i?'step':undefined}>{i+1}. {t(key)}</li>)}</ol>
  <h3 ref={heading} tabIndex={-1}>{t(['authorAbout','authorSupplies','authorInstructions','authorPreview'][stage]!)}</h3>
  <form onSubmit={event=>{event.preventDefault();if(valid){if(stage<3)setStage(stage+1);else void submit();}}}>
  <fieldset disabled={frozen}>
  {stage===0&&<>
   <Field label={t('importNameLabel')}><input autoFocus required maxLength={200} value={title} onChange={e=>setTitle(e.target.value)}/></Field>
   <Field label={t('authorCreator')}><input maxLength={200} value={creator} onChange={e=>setCreator(e.target.value)}/></Field>
   <Field label={t('authorDescription')}><textarea maxLength={4000} value={description} onChange={e=>setDescription(e.target.value)}/></Field>
   <Field label={t('nativeCraft')}><select value={craft} onChange={e=>setCraft(e.target.value)}><option value="crochet">{t('nativeCraft_crochet')}</option><option value="knitting">{t('nativeCraft_knitting')}</option></select></Field>
   {craft==='crochet'&&<Field label={t('authorTerms')}><select value={terms} onChange={e=>setTerms(e.target.value)}><option value="us">{t('nativeTerms_us')}</option><option value="uk">{t('nativeTerms_uk')}</option></select></Field>}
  </>}
  {stage===1&&<>
   <p>{t('authorOptional')}</p>
   <Field label={t('authorSizes')} hint={t('authorSizesHint')}><input value={sizes} maxLength={400} onChange={e=>setSizes(e.target.value)}/></Field>
   <Field label={t('authorMaterials')}><textarea value={materials} maxLength={2000} onChange={e=>setMaterials(e.target.value)}/></Field>
   <Field label={t('authorHook')}><input value={hook} maxLength={200} onChange={e=>setHook(e.target.value)}/></Field>
   <Field label={t('authorGauge')}><input value={gauge} maxLength={200} onChange={e=>setGauge(e.target.value)}/></Field>
  </>}
  {stage===2&&<>
   <p>{t('authorStepsHint')}</p>
   {sections.map((s,i)=><section className="create-pattern-section" key={i}>
    <Field label={t('authorSection')}><input value={s.title} maxLength={120} onChange={e=>setSection(i,'title',e.target.value)}/></Field>
   <Field label={t('authorInstructions')}><textarea aria-label={t('authorInstructions')} required rows={10} value={s.text} maxLength={32000} onChange={e=>setSection(i,'text',e.target.value)}/></Field>
    {sections.length>1&&<button type="button" className="project-button" onClick={()=>setSections(items=>items.filter((_,n)=>n!==i))}>{t('authorRemoveSection')}</button>}
   </section>)}
   <button type="button" className="project-button" disabled={sections.length>=100} onClick={()=>setSections([...sections,{title:'',text:''}])}>{t('authorAddSection')}</button>
  </>}
  {stage===3&&<article className="create-pattern-preview"><h2>{title}</h2>{creator&&<p>{creator}</p>}{description&&<p>{description}</p>}
   <dl>{[[t('authorSizes'),sizes],[t('authorMaterials'),materials],[t('authorHook'),hook],[t('authorGauge'),gauge]].map(([label,value])=>value?<div key={label}><dt>{label}</dt><dd>{value}</dd></div>:null)}</dl>
   {sections.map((s,i)=><section key={i}>{s.title&&<h3>{s.title}</h3>}{s.text.split(/\n\s*\n/).filter(Boolean).map((p,n)=><p key={n}>{p}</p>)}</section>)}
   <p className="project-hint">{t('authorPrivate')}</p></article>}
  </fieldset>
  {error&&<p className="project-error" role="alert">{error}</p>}
  <div className="create-pattern-actions">
   {stage>0&&!frozen&&<button type="button" className="project-button" onClick={()=>setStage(stage-1)}>{t('back')}</button>}
   <button type="submit" className="project-button project-button--main" disabled={busy||!valid}>{t(busy?'authorSaving':stage<3?'authorNext':'authorCreate')}</button>
   {Boolean(pending.current)&&!busy&&<p className="project-hint">{t('authorRetryHint')}</p>}
  </div>
  </form>
 </section>;
}
