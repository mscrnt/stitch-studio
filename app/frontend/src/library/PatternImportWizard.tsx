import {useEffect,useRef,useState} from 'react';
import {ArrowLeft,ArrowRight,BookOpen,Check,ImagePlus,PanelRightOpen,Pencil,Ellipsis,ZoomIn,ZoomOut} from 'lucide-react';
import {ApiError,newId} from '../projects/api.ts';
import {useApp} from '../projects/app.ts';
import {isCurrent} from '../offline/visit.ts';
import {fill,type Translate} from '../projects/text.ts';
import {FormDialog,Field} from '../stash/parts.tsx';
import {explain,type DetailKey} from './api.ts';
import {guideSuggestions,guideSteps,guideStart,instructionBlocks,organiseGuide,type ImportGuide} from './importGuide.ts';
import {readGuide,readGuideRoles,saveGuide} from './importGuideApi.ts';
import {figureAddress} from '../projects/NativeFigures.tsx';
import {approveDraft,readDraft,saveDraft,draftPicture,marked,spansOf,statementOf,fresh,sha256,withEntry,sameReview,
  type Approved,type DocumentAnswer,type Node,type Review} from './native.ts';
import NativeFigurePicker from './NativeFigurePicker.tsx';
import './importGuide.css';

const STAGES=['guideAbout','guideSupplies','guideInstructions','guidePreview'] as const;
const LIMITS:Partial<Record<DetailKey,number>>={designer:200,materials:2000,hook_sizes:200,gauge:500,dimensions:500};
const valueKey=(guide:ImportGuide)=>JSON.stringify([guide.title,guide.details,guide.base]);
function stepName(node:Node,index:number,t:Translate){
  if(node.label)return String(node.label);
  if(node.type==='row')return `${t(node.unit==='round'?'nativeRound':'nativeRow')} ${node.from}${node.to!==node.from?`–${node.to}`:''}`;
  if(node.type==='setup')return t('guideGettingStarted');
  return fill(t('guideStepNumber'),{n:index+1});
}
function words(answer:DocumentAnswer,node:Node){
  const statement=statementOf(answer.document,node.id);
  return String(node.text??answer.document.review.corrections.find(entry=>entry.target===statement?.target)?.text??statement?.text??'');
}

export default function PatternImportWizard({id,t,onBack,onClose,onAdvanced,onApproved}: {
  id:string;recipe:{id:string;title:string};t:Translate;onBack?:()=>void;onClose:()=>void;onAdvanced:()=>void;onApproved?:(value:Approved)=>void;
}){
  const {visit}=useApp();
  const [answer,setAnswer]=useState<DocumentAnswer|null>(null),[guide,setGuide]=useState<ImportGuide|null>(null);
  const [stage,setStage]=useState(0),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const [at,setAt]=useState(0),[editing,setEditing]=useState(false),[body,setBody]=useState(''),[label,setLabel]=useState('');
  const [sourceOpen,setSourceOpen]=useState(false),[page,setPage]=useState(1),[sourceView,setSourceView]=useState<'page'|'text'>('page');
  const [pictureEditor,setPictureEditor]=useState(false);
  const [conflict,setConflict]=useState(false);
  const alive=useRef(true),last=useRef(''),operations=useRef(new Map<string,string>());
  const heading=useRef<HTMLHeadingElement>(null);
  const content=useRef<HTMLElement>(null),rail=useRef<HTMLElement>(null),sourceToggle=useRef<HTMLButtonElement>(null);
  const options=useRef<HTMLDetailsElement>(null);
  const sourceBack=useRef<HTMLButtonElement>(null);
  const closeSource=()=>{setSourceOpen(false);requestAnimationFrame(()=>sourceToggle.current?.focus());};
  const operation=(key:string)=>operations.current.get(key)??operations.current.set(key,newId()).get(key)!;
  const current=()=>alive.current&&isCurrent(visit);
  const reportError=(reason:unknown)=>{
    if(current()&&reason instanceof ApiError&&['guide_changed','guide_pattern_changed','stale_draft'].includes(reason.code))setConflict(true);
    if(current())setError(reason instanceof ApiError&&['guide_changed','guide_pattern_changed','stale_draft'].includes(reason.code)?t('guideChanged'):
      reason instanceof ApiError&&reason.code==='guide_source_changed'?t('guideSourceChanged'):explain(reason,t));
  };
  const load=async(rebase=false)=>{
    const [doc,stored]=await Promise.all([readDraft(id),readGuide(id)]);
    if(!current())return;
    if(stored.version===0){const suggestion=guideSuggestions(doc.document,stored.title,stored.details);stored.title=suggestion.title;stored.details=suggestion.details;}
    if(rebase&&stored.base!==stored.current.base)Object.assign(stored,stored.current);
    setAnswer(doc);setGuide(stored);setStage(stored.stage);last.current=valueKey(stored);setError('');setConflict(false);setEditing(false);
    if(stored.base!==stored.current.base){setConflict(true);setError(t('guideChanged'));}
  };
  useEffect(()=>{alive.current=true;void load().catch(reportError);return()=>{alive.current=false;};},[id,visit]);
  useEffect(()=>{heading.current?.focus({preventScroll:true});},[stage]);
  useEffect(()=>{
    const media=window.matchMedia('(max-width:899px)');
    const apply=()=>{for(const element of [content.current,rail.current,sourceToggle.current])if(element)element.inert=sourceOpen&&media.matches;};
    const escape=(event:KeyboardEvent)=>{
      if(event.key!=='Escape')return;
      if(options.current?.open){event.preventDefault();event.stopImmediatePropagation();options.current.open=false;options.current.querySelector('summary')?.focus();return;}
      if(sourceOpen&&media.matches){event.preventDefault();event.stopImmediatePropagation();closeSource();}
    };
    const outside=(event:PointerEvent)=>{if(options.current?.open&&!options.current.contains(event.target as globalThis.Node))options.current.open=false;};
    apply();if(sourceOpen&&media.matches)sourceBack.current?.focus();media.addEventListener('change',apply);document.addEventListener('keydown',escape,true);document.addEventListener('pointerdown',outside,true);
    return()=>{media.removeEventListener('change',apply);document.removeEventListener('keydown',escape,true);document.removeEventListener('pointerdown',outside,true);for(const element of [content.current,rail.current,sourceToggle.current])if(element)element.inert=false;};
  },[sourceOpen,answer]);
  const steps=answer?guideSteps(answer.document):[];
  const chosen=steps[Math.min(at,Math.max(0,steps.length-1))];
  useEffect(()=>{
    if(stage!==2||!answer||!chosen)return;
    const region=answer.document.source.regions.find(region=>spansOf(chosen.node).has(region.id));
    if(region)setPage(region.page);
  },[stage,chosen?.node.id]);
  const dirty=!!guide&&valueKey(guide)!==last.current||editing&&!!chosen&&!!answer&&(body!==words(answer,chosen.node)||label!==String(chosen.node.label??''));
  const setDetail=(key:DetailKey,value:string)=>setGuide(now=>now?{...now,details:{...now.details,[key]:value}}:now);
  const saveReview=async(review:Review)=>{
    if(!answer)return null;
    await saveDraft(id,{operation_id:operation(`draft:${answer.version}:${JSON.stringify(review)}`),base_version:answer.version,base_sha256:answer.document_sha256,review,
      ...(answer.document.review.profile==='community-en/12'&&review.profile==='source-cards/1'?{organize:true}:{})});
    const next=await readDraft(id);if(current())setAnswer(next);return next;
  };
  const saveEdit=async()=>{
    if(!editing||!answer||!chosen)return answer;
    const source=statementOf(answer.document,chosen.node.id);if(!source)return answer;
    let review=answer.document.review;
    if(body!==words(answer,chosen.node)){
      const previous=review.corrections.find(entry=>entry.target===source.target);
      review=withEntry(review,{kind:'corrections',entry:{id:previous?.id??fresh(review),target:source.target,target_sha256:await sha256(source.text),text:body.trim(),reason:t('guideChangeNote')}});
    }
    const card=review.classifications.find(entry=>entry.span&&entry.target===chosen.node.id);
    if(card&&label!==String(card.label??''))review=withEntry(review,{kind:'classifications',entry:{...card,label:label.trim()||null}});
    const next=sameReview(review,answer.document.review)?answer:await saveReview(review);
    if(current())setEditing(false);return next;
  };
  const navigate=async(to:number)=>{
    if(!guide||!answer||busy)return;
    setBusy(true);setError('');
    try{
      let doc=await saveEdit();
      const terms=guide.details.terminology||doc?.document.settings.terminology||'unknown';
      if(doc&&to>=2&&doc.document.review.settings.terminology!==terms){
        doc=await saveReview({...doc.document.review,settings:{...doc.document.review.settings,terminology:terms as Review['settings']['terminology']}});
      }
      if(to>=2&&doc&&['community-en/12','source-cards/1'].includes(doc.document.review.profile??'')){
        const suggestions=guideSuggestions(doc.document,guide.title,guide.details);
        const roles=await readGuideRoles(id);
        if(roles.document_sha256!==doc.document_sha256){setConflict(true);setError(t('guideChanged'));return;}
        const next=await organiseGuide(doc.document,doc.document.review,suggestions.about,t('guideOrganiseNote'),new Set(roles.references));
        if(!sameReview(next,doc.document.review))doc=await saveReview(next);
      }
      const saved=await saveGuide(id,{...guide,stage:to});
      if(current()){setGuide(saved);last.current=valueKey(saved);setStage(to);setPictureEditor(false);if(to<2)setAt(0);else if(stage<2&&to===2&&doc)setAt(guideStart(doc.document));}
    }catch(reason){reportError(reason);}finally{if(current())setBusy(false);}
  };
  const changeStep=async(index:number)=>{
    if(!answer||busy)return;setBusy(true);setError('');
    try{await saveEdit();if(current()){setAt(index);const node=steps[index]?.node;if(node){const region=answer.document.source.regions.find(region=>spansOf(node).has(region.id));if(region)setPage(region.page);}}}
    catch(reason){reportError(reason);}finally{if(current())setBusy(false);}
  };
  const edit=()=>{if(!chosen||!answer)return;setBody(words(answer,chosen.node));setLabel(String(chosen.node.label??''));setEditing(true);};
  const finish=async()=>{
    if(!answer||!guide||busy)return;setBusy(true);setError('');
    try{
      const saved=await saveGuide(id,{...guide,stage:3});if(!current())return;setGuide(saved);last.current=valueKey(saved);
      const value=await approveDraft(id,{operation_id:operation(`approve:${answer.version}:${saved.version}`),version:answer.version,document_sha256:answer.document_sha256,
        source_revision_id:answer.draft.revision_id,manifest_sha256:answer.draft.manifest_sha256,source_reviewed:true,guide_version:saved.version});
      if(current()){onApproved?.(value);if(!onApproved)onClose();}
    }catch(reason){reportError(reason);}finally{if(current())setBusy(false);}
  };
  const figure=async(review:Review)=>{setBusy(true);setError('');try{await saveReview(review);if(current())setPictureEditor(false);}catch(reason){reportError(reason);}finally{if(current())setBusy(false);}};
  const advanced=async()=>{
    if(answer?.draft.status!=='open'){onAdvanced();return;}
    if(!guide||busy)return;setBusy(true);setError('');
    try{await saveEdit();await saveGuide(id,{...guide,stage});if(current())onAdvanced();}
    catch(reason){reportError(reason);}finally{if(current())setBusy(false);}
  };
  const focusSource=(key?:DetailKey)=>{
    if(!answer)return;
    let region;
    if(stage===2&&chosen)region=answer.document.source.regions.find(region=>spansOf(chosen.node).has(region.id));
    else if(key)region=answer.document.source.regions.find(region=>new RegExp(key==='designer'?'design|written|by':key==='hook_sizes'?'hook|needle':key==='dimensions'?'size|measurement':key==='materials'?'yarn|material':key,'i').test(region.text));
    if(region)setPage(region.page);
  };
  const canFinish=!!answer?.document.summary.approvable&&answer.draft.status==='open';
  const beginning=answer?guideStart(answer.document):0;
  const previewStep=({node,section}:{node:Node;section:string|null},index:number)=><section key={node.id}>
    {section&&section!==steps[index-1]?.section&&<h3>{section}</h3>}
    <h4>{stepName(node,index,t)}</h4><WorkingWords text={answer?words(answer,node):''}/>
    <button type="button" className="project-button" onClick={()=>{setAt(index);void navigate(2);}}><Pencil size={16}/>{t('edit')}</button>
  </section>;
  const footer=guide&&<div className="import-guide-footer">
    {(stage>0||onBack)&&<button type="button" className="project-button" disabled={busy} onClick={()=>{
      if(stage>0){void navigate(stage-1);return;}
      if(!guide||answer?.draft.status!=='open'){onBack?.();return;}
      setBusy(true);void saveGuide(id,guide).then(()=>{if(current())onBack?.();}).catch(reportError).finally(()=>{if(current())setBusy(false);});
    }}><ArrowLeft size={18}/>{t('back')}</button>}
    <span>{fill(t('guideProgress'),{n:stage+1,total:4})}</span>
    {stage<3?<button type="button" className="project-button project-button--main" data-guide-next disabled={busy||!guide.title.trim()||editing&&!body.trim()} onClick={()=>void navigate(stage+1)}>{t(STAGES[stage+1]!)}<ArrowRight size={18}/></button>:
      <button type="button" className="project-button project-button--main" data-guide-finish disabled={busy||!canFinish} onClick={()=>void finish()}><Check size={18}/>{t('guideUsePattern')}</button>}
  </div>;
  return <FormDialog className="import-guide-dialog" title={t('guideTitle')} t={t} busy={busy} dirty={dirty} error={error} onClose={onClose} footer={footer}
    headerActions={<details ref={options} className="import-guide-options"><summary aria-label={t('headerMoreOptions')} onClick={event=>{if(busy)event.preventDefault();}}><Ellipsis size={20}/></summary>
      <button type="button" className="project-button" data-native-mode="guided" onClick={()=>void advanced()} disabled={busy||!answer}>{t('nativeAdvancedMode')}</button>
    </details>}>
    {!answer||!guide?<div className="import-guide-loading"><p role="status">{t('loading')}</p><button type="button" className="project-button" onClick={onAdvanced}>{t('nativeAdvancedMode')}</button></div>:
    <div className="import-guide" data-guided-import data-guide-stage={stage}>
      <nav ref={rail} className="import-guide-stages" aria-label={t('guideProgressLabel')}>
        {STAGES.map((key,index)=><button type="button" className="project-button" key={key} data-guide-stage-button={index} aria-current={stage===index?'step':undefined} disabled={busy||index>stage+1} onClick={()=>void navigate(index)}><span>{index+1}</span>{t(key)}</button>)}
      </nav>
      <button ref={sourceToggle} type="button" className="project-button import-guide-source-toggle" aria-expanded={sourceOpen} onClick={()=>setSourceOpen(true)}><PanelRightOpen size={18}/> {t('guideSeeOriginal')}</button>
      <main ref={content} className="import-guide-content" data-guide-content>
        {conflict&&<div className="project-note"><p>{t('guideReloadHint')}</p><button type="button" className="project-button" onClick={()=>{setBusy(true);void load(true).catch(reportError).finally(()=>{if(current())setBusy(false);});}}>{t('guideReload')}</button></div>}
        <h3 tabIndex={-1} ref={heading}>{t(STAGES[stage]!)}</h3>
        <p className="project-hint">{t(['guideAboutHint','guideSuppliesHint','guideInstructionsHint','guidePreviewHint'][stage]!)}</p>
        {stage===0&&<>
          <Field label={t('guidePatternName')}><input data-guide-title value={guide.title} maxLength={300} onChange={event=>setGuide({...guide,title:event.target.value})} onFocus={()=>setPage(1)}/></Field>
          <Field label={t('guideCreator')} hint={t('guideOptional')}><input data-guide-creator value={guide.details.designer} maxLength={200} onChange={event=>setDetail('designer',event.target.value)} onFocus={()=>focusSource('designer')}/></Field>
          <section className="import-guide-picture"><h4>{t('guidePictures')}</h4><p className="project-hint">{t('guidePicturesHint')}</p>
            {answer.document.figures?.slice(0,1).map(item=><img key={item.id} src={figureAddress(item)} alt={item.caption}/>)}
            {answer.draft.kind==='pdf'&&<button type="button" className="project-button" onClick={()=>setPictureEditor(value=>!value)}><ImagePlus size={18}/>{t('guideChoosePicture')}</button>}
            {pictureEditor&&<NativeFigurePicker draft={id} page={page} fileSha={answer.document.source.file_sha256} review={answer.document.review} t={t} compact onChange={next=>void figure(next)}/>}
          </section>
        </>}
        {stage===1&&<div className="import-guide-supplies">
          {(['materials','hook_sizes','gauge','dimensions'] as DetailKey[]).map(key=><Field key={key} label={t(`detail_${key}`)} hint={t('guideOptional')}>
            {key==='materials'?<textarea rows={5} data-guide-detail={key} maxLength={LIMITS[key]} value={guide.details[key]} onFocus={()=>focusSource(key)} onChange={event=>setDetail(key,event.target.value)}/>:
              <input data-guide-detail={key} maxLength={LIMITS[key]} value={guide.details[key]} onFocus={()=>focusSource(key)} onChange={event=>setDetail(key,event.target.value)}/>}
          </Field>)}
          <Field label={t('guideTerms')}><select value={guide.details.terminology||answer.document.settings.terminology} onChange={event=>setDetail('terminology',event.target.value==='unknown'?'':event.target.value)}>
            {(['unknown','us','uk'] as const).map(value=><option key={value} value={value}>{t(`nativeTerms_${value}`)}</option>)}
          </select></Field>
        </div>}
        {stage===2&&<>
          {!chosen?<p>{t('guideNoSteps')}</p>:<>
            <div className="import-guide-step-nav"><button type="button" className="project-button" disabled={busy||at===0} onClick={()=>void changeStep(at-1)} aria-label={t('guidePreviousStep')}><ArrowLeft size={18}/></button>
              <label><span>{t('guideChooseStep')}</span><select value={Math.min(at,steps.length-1)} onChange={event=>void changeStep(Number(event.target.value))}>{steps.map(({node,section},i)=><option key={node.id} value={i}>{section?section+' · ':''}{stepName(node,i,t)}</option>)}</select></label>
              <button type="button" className="project-button" disabled={busy||at>=steps.length-1} onClick={()=>void changeStep(at+1)} aria-label={t('guideNextStep')}><ArrowRight size={18}/></button></div>
            <article className="import-guide-step" data-guide-step={chosen.node.id}>
              {chosen.section&&<p className="import-guide-section">{chosen.section}</p>}<h4>{stepName(chosen.node,at,t)}</h4>
              {editing?<>
                {chosen.node.type==='work'&&<Field label={t('guideStepName')}><input value={label} maxLength={120} onChange={event=>setLabel(event.target.value)}/></Field>}
                <Field label={t('guideStepWords')}><textarea aria-label={t('guideStepWords')} rows={10} value={body} maxLength={8000} onChange={event=>setBody(event.target.value)} autoFocus/></Field>
                <button type="button" className="project-button" onClick={()=>{setBusy(true);void saveEdit().catch(reportError).finally(()=>{if(current())setBusy(false);});}} disabled={!body.trim()}>{t('guideDoneEditing')}</button>
              </>:<><WorkingWords text={words(answer,chosen.node)}/><button type="button" className="project-button" onClick={edit}><Pencil size={16}/>{t('guideEditStep')}</button></>}
            </article>
            <p className="project-hint">{fill(t('guideInstructionsProgress'),{n:at+1,total:steps.length})}</p>
          </>}
        </>}
        {stage===3&&<div className="import-guide-preview" data-guide-preview>
          <h2>{guide.title}</h2>{guide.details.designer&&<p className="import-guide-byline">{guide.details.designer}</p>}
          {answer.document.figures?.slice(0,1).map(figure=><img className="import-guide-cover" key={figure.id} src={figureAddress(figure)} alt={figure.caption}/>)}
          <dl>{(['materials','hook_sizes','gauge','dimensions'] as DetailKey[]).filter(key=>guide.details[key]).map(key=><div key={key}><dt>{t(`detail_${key}`)}</dt><dd>{guide.details[key]}</dd></div>)}</dl>
          {beginning>0&&<details className="import-guide-references"><summary>{t('readerReference')}</summary>{steps.slice(0,beginning).map(previewStep)}</details>}
          {steps.slice(beginning).map((step,index)=>previewStep(step,index+beginning))}
          {answer.document.figures&&answer.document.figures.length>0&&<details className="import-guide-references"><summary>{t('guideOriginalPictures')}</summary>{answer.document.figures.map(figure=><figure key={figure.id}><img src={figureAddress(figure)} alt={figure.caption}/><figcaption>{figure.caption}</figcaption></figure>)}</details>}
          {!canFinish&&<div className="project-note"><p>{t('guideNeedsEdit')}</p><button type="button" className="project-button" onClick={()=>void advanced()}>{t('nativeAdvancedMode')}</button></div>}
        </div>}
      </main>
      <aside className={`import-guide-source ${sourceOpen?'is-open':''}`} aria-label={t('extractOriginal')}>
        <div className="import-guide-source-head"><button ref={sourceBack} type="button" className="project-button import-guide-source-back" onClick={closeSource}><ArrowLeft size={18}/>{t('guideBackToPattern')}</button>
          <h3><BookOpen size={18}/>{t('extractOriginal')}</h3><select aria-label={t('extractGoTo')} value={page} onChange={event=>setPage(Number(event.target.value))}>{answer.document.source.pages.map(item=><option key={item.number} value={item.number}>{fill(t('guidePage'),{n:item.number,total:answer.document.source.pages.length})}</option>)}</select>
          {answer.draft.kind==='pdf'&&<div className="projects-filter"><button type="button" aria-pressed={sourceView==='page'} onClick={()=>setSourceView('page')}>{t('guidePageView')}</button><button type="button" aria-pressed={sourceView==='text'} onClick={()=>setSourceView('text')}>{t('guideTextView')}</button></div>}
        </div>
        <GuideSource id={id} answer={answer} page={page} view={sourceView} highlight={chosen&&stage===2?spansOf(chosen.node):new Map()} t={t}/>
      </aside>
    </div>}
  </FormDialog>;
}

function WorkingWords({text}:{text:string}){
  return <div className="import-guide-working-words">{instructionBlocks(text).flatMap(part=>part.split(/\n\s*\n/u)).map((part,index)=><p key={index}>{part.replace(/([^\n])\n(?!\s*\n|\s*[-*•]|\s*\d+[.)]\s)/gu,'$1 ')}</p>)}</div>;
}
function GuideSource({id,answer,page,view,highlight,t}:{id:string;answer:DocumentAnswer;page:number;view:'page'|'text';highlight:Map<string,[number,number][]>;t:Translate}){
  const [picture,setPicture]=useState<string|null>(null),[failed,setFailed]=useState(false);
  const [zoom,setZoom]=useState(1);
  useEffect(()=>setZoom(1),[page,id]);
  useEffect(()=>{let active=true,url='';setPicture(null);setFailed(false);if(answer.draft.kind!=='pdf')return;
    void draftPicture(id,page).then(({data})=>{url=URL.createObjectURL(data);if(active)setPicture(url);else URL.revokeObjectURL(url);},()=>{if(active)setFailed(true);});
    return()=>{active=false;if(url)URL.revokeObjectURL(url);};},[id,page,answer.draft.kind]);
  return <>{answer.draft.kind==='pdf'&&view==='page'&&<div className="import-guide-zoom">
    <button type="button" className="project-button" aria-label={t('projectZoomOut')} disabled={zoom<=1} onClick={()=>setZoom(value=>Math.max(1,value-.5))}><ZoomOut size={18}/></button>
    <button type="button" className="project-button" onClick={()=>setZoom(1)}>{t('nativeFigureFit')}</button>
    <button type="button" className="project-button" aria-label={t('projectZoomIn')} disabled={zoom>=3} onClick={()=>setZoom(value=>Math.min(3,value+.5))}><ZoomIn size={18}/></button>
  </div>}<div className="import-guide-source-scroll">
    {answer.draft.kind==='pdf'&&view==='page'?(picture?<img style={{width:`${zoom*100}%`,maxWidth:'none'}} src={picture} alt={fill(t('guidePage'),{n:page,total:answer.document.source.pages.length})}/>:<p role="status">{t(failed?'extractNoPicture':'loading')}</p>):
      answer.document.source.regions.filter(region=>region.page===page).map(region=><p key={region.id} data-source-region={region.id}>{marked(region.text,highlight.get(region.id)??[]).map((part,index)=>part.marked?<mark key={index}>{part.text}</mark>:part.text)}</p>)}
  </div></>;
}
