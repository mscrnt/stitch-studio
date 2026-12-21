import { useCallback,useEffect,useRef,useState } from 'react';
import { useApp } from '../projects/app.ts';
import { isCurrent } from '../offline/visit.ts';
import { newId } from '../projects/api.ts';
import { Field,FormDialog } from '../stash/parts.tsx';
import { loadExtraction } from '../library/extraction.ts';
import { errorText } from './errors.ts';
import { money } from './UsagePanel.tsx';
import {fill} from '../projects/text.ts';
import SuggestionDialog from './SuggestionDialog.tsx';
import SourceAreaPicker from '../library/SourceAreaPicker.tsx';
import type {Approved} from '../library/native.ts';
import * as api from './api.ts';
import './import-ai.css';

export default function ConsentDialog({recipe,extraction,craft='',terms='unknown',onClose,onApproved,targetDraft,onStarted,firstPassage:initialFirst=1}:{recipe:string;extraction:string;craft?:string;terms?:string;onClose:()=>void;onApproved?:(approved:Approved)=>void;targetDraft?:string|null;onStarted?:(attempt:api.Attempt,draft?:string|null)=>void;firstPassage?:number}){
  const {t,visit,language:uiLanguage}=useApp();const [settings,setSettings]=useState<api.Settings|null>(null),[connection,setConnection]=useState('');
  const [chosenCraft,setCraft]=useState(craft==='auto'?'':craft),[language,setLanguage]=useState('en'),[terminology,setTerms]=useState(terms);
  const [first,setFirst]=useState('1'),[last,setLast]=useState('1'),[pages,setPages]=useState(0);
  const [firstPassage,setFirstPassage]=useState(String(initialFirst)),[passageCount,setPassageCount]=useState('32');
  const [workingDraft,setWorkingDraft]=useState(targetDraft);
  const [optionsOpen,setOptionsOpen]=useState(!craft||craft==='auto');
  const [includeLabels,setIncludeLabels]=useState(false);
  const [canImages,setCanImages]=useState(false),[includeImages,setIncludeImages]=useState(false),[imageViews,setImageViews]=useState<api.ImageView[]>([]);
  const [requestOpen,setRequestOpen]=useState(false);
  const [value,setValue]=useState<api.ConsentPreview|null>(null),[accepted,setAccepted]=useState(false),[receipt,setReceipt]=useState<api.Attempt|null>(null);
  const [busy,setBusy]=useState(false),[error,setError]=useState('');const operation=useRef(newId()),approval=useRef(newId());
  const body=useRef<string|null>(null),sent=useRef(false);
  const loadSourcePage=useCallback((page:number)=>api.sourceImage(extraction,page),[extraction]);
  useEffect(()=>{let alive=true;void Promise.all([api.read(),loadExtraction(extraction)]).then(([next,source])=>{
    if(!alive||!isCurrent(visit))return;setSettings(next);setPages(source.page_count??0);setLast(String(source.page_count??1));setCanImages(source.kind==='pdf');
    const offered=[...next.personal,...next.server].filter(c=>!c.needs);
    setConnection(offered.find(c=>c.id===next.default.connection_id)?.id??offered[0]?.id??'');
  }).catch(problem=>{if(alive&&isCurrent(visit))setError(errorText(t,problem));});
    return()=>{alive=false;if(body.current&&!sent.current&&isCurrent(visit))void api.removePreview(body.current).catch(()=>{});};
  },[recipe,extraction,visit]);
  const change=()=>{operation.current=newId();setError('');};
  const start=async()=>{setBusy(true);setError('');try{
    const scope=Array.from({length:Number(last)-Number(first)+1},(_,i)=>Number(first)+i);
    const result=await api.preview(recipe,extraction,connection,{craft:chosenCraft,language,terminology,pages:scope,first_passage:Number(firstPassage),passage_count:Number(passageCount),include_page_furniture:includeLabels,draft_id:workingDraft,
      image_views:includeImages?imageViews:undefined},operation.current);
    if(isCurrent(visit)){setValue(result);body.current=result.id;setAccepted(false);approval.current=newId();}
  }catch(problem){if(isCurrent(visit))setError(errorText(t,problem));}finally{setBusy(false);}};
  const submit=async()=>{if(!value||!accepted||!value.execution_ready)return;setBusy(true);setError('');try{
    const result=await api.confirm(value,approval.current);if(isCurrent(visit)){sent.current=true;setReceipt(result);onStarted?.(result,workingDraft);}
  }catch(problem){if(isCurrent(visit))setError(errorText(t,problem));}finally{setBusy(false);}};
  const valid=Boolean(connection&&chosenCraft&&Number.isInteger(Number(first))&&Number.isInteger(Number(last))&&Number(first)>=1&&Number(last)>=Number(first)&&Number(last)<=pages
    &&Number.isInteger(Number(firstPassage))&&Number(firstPassage)>=1&&Number(firstPassage)<=2000&&Number.isInteger(Number(passageCount))&&Number(passageCount)>=1&&Number(passageCount)<=32
    &&(!includeImages||(imageViews.length>0&&imageViews.length<=4&&imageViews.every(v=>Number.isInteger(v.page)&&v.page>=1&&v.page<=pages&&v.crop.every(n=>Number.isFinite(n)&&n>=0&&n<=1)&&v.crop[2]-v.crop[0]>=.02&&v.crop[3]-v.crop[1]>=.02))));
  const offered=settings?[...settings.personal,...settings.server]:[];
  if(receipt)return <SuggestionDialog attempt={receipt.id} onClose={onClose} onApproved={onApproved} targetDraft={workingDraft} onApplied={setWorkingDraft} onNext={(next,draft)=>{
    if(draft)setWorkingDraft(draft);
    setReceipt(null);setValue(null);setAccepted(false);setFirstPassage(String(next));body.current=null;sent.current=false;operation.current=newId();approval.current=newId();
  }}/>;
  return <FormDialog t={t} title={t('importAiReviewRequest')} action={receipt?undefined:t(value?'importAiSend':'importAiPreview')} busy={busy} error={error} wide onClose={onClose}
    onSubmit={receipt?undefined:()=>void(value?submit():start())} disabled={value?!accepted||value.stale||!value.execution_ready:!valid}>
    <div className="import-ai-content">
    {receipt?<p role="status">{t('importAiQueued')}</p>:value?<>
      <p>{t('importAiNothingSent')}</p><h4>{t('importAiDestination')}</h4>
      <p>{t(`importAiProvider_${value.destination.provider}`)} · {value.destination.model}</p><p className="import-ai-address">{value.destination.base_url}</p>
      <p>{t('importAiField_response_mode')}: {t(value.destination.response_mode==='native_tools'?'importAiResponseNative':value.destination.response_mode==='json_schema'?'importAiResponseSchema':'importAiResponsePrompt')}</p>
      {value.destination.provider==='openai_compatible'&&<p>{t('importAiField_thinking')}: {t(`importAiThinking_${value.destination.thinking??'default'}`)}</p>}
      <p>{t(value.funding==='server'?'importAiFundedUsage':'importAiPersonalFunding')}</p>
      <p>{t('importAiSource')}: {value.source.filename} · {t('importAiVersion')}: {value.source.revision} · {value.source.pages.join(', ')}</p>
      <p data-ai-passage-range>{t('importAiPassages')}: {value.source.passages.first}–{value.source.passages.last} / {value.source.passages.total}</p><p>{t('importAiBatchHint')}</p>
      {value.source.omitted_page_furniture>0&&<p>{t('importAiPageLabelsOmitted').replace('{count}',String(value.source.omitted_page_furniture))}</p>}
      <p>{t(value.payload.input.scope.text_only?'importAiTextOnly':'importAiImagePreviewHint')}</p>
      {['stitch-import-library/11','stitch-import-library/12','stitch-import-library/13'].includes(value.payload.input.library?.schema??'')&&<p data-ai-source-tools-hint>{t('importAiSourceBuiltHint')}</p>}
      {!!value.payload.images?.length&&<div className="import-ai-images" data-ai-request-images>
        {value.payload.images.map((view,i)=><figure key={i}>
          <img src={`data:image/png;base64,${view.image.base64}`} alt={fill(t('importAiImageNumber'),{n:i+1})}/>
          <figcaption>{fill(t('readerSourcePage'),{n:view.page})}</figcaption>
          <a className="project-button" href={`data:image/png;base64,${view.image.base64}`} download={`source-page-${view.page}-${i+1}.png`}>{t('download')}</a>
          {view.context&&<details className="import-ai-image-text" data-ai-image-text>
            <summary>{t('importAiImageText')}</summary>
            {view.context.status==='text'?<>
              <p>{t('importAiImageTextHint')}</p>
              <ul>{view.context.lines.map(line=><li key={line.id}>{line.text}</li>)}</ul>
            </>:<p>{t(view.context.status==='no_text'?'importAiImageNoText':'importAiImageTextUnavailable')}</p>}
            {view.context.truncated&&<p>{t('importAiImageTextTruncated')}</p>}
          </details>}
        </figure>)}
      </div>}
      {value.source.needs_ocr_pages>0&&<p>{t('importAiOcrMissing')}</p>}
      <p>{value.quoted_cost===null?t('importAiLocalCost'):`${t('importAiReserved')}: ${money(value.destination.currency,value.quoted_cost)}`}</p>
      {value.destination.billing==='hosted'&&<p>{t('importAiRateDate')}: {value.destination.rate_date} · {value.rates.input} / {value.rates.output} {t('importAiPerMillion')}</p>}
      <p>{t('importAiQuoteHint')}</p><p>{t('importAiValidUntil')}: {new Date(value.expires_at).toLocaleString()}</p>
      {!!value.payload.images?.length&&value.destination.billing==='hosted'&&<p>{t('importAiImageCostHint')}</p>}
      <div className="import-ai-source" data-ai-request-text>{value.payload.input.regions.map(r=><p key={`${r.page}:${r.id}`}>{r.text}</p>)}</div>
      <details onToggle={e=>setRequestOpen(e.currentTarget.open)}><summary>{t('importAiFullRequest')}</summary><pre className="import-ai-source">{requestOpen?JSON.stringify(value.payload,null,2):''}</pre></details>
      <label className="import-ai-check"><input name="send-confirm" type="checkbox" checked={accepted} onChange={e=>setAccepted(e.target.checked)}/>{t(value.payload.images?.length?'importAiSendImagesConsent':'importAiSendConsent')}</label>
      {(!value.execution_ready||value.stale)&&<p role="status">{t(value.stale?'importAiRefreshPreview':'importAiNotReady')}</p>}
      <button type="button" className="project-button" disabled={busy} onClick={()=>{void api.removePreview(value.id).catch(()=>{});body.current=null;setValue(null);setAccepted(false);operation.current=newId();}}>{t('importAiChangeRequest')}</button>
    </>:settings?<>
      <p>{t('importAiPrepareHint')}</p>
      <Field label={t('importAiConnection')}><select name="ai-connection" value={connection} onChange={e=>{setConnection(e.target.value);change();}}><option value="">{t('importAiChooseConnection')}</option>
        {(['personal','server'] as const).map(scope=><optgroup key={scope} label={t(scope==='personal'?'importAiMine':'importAiServer')}>
          {offered.filter(c=>c.scope===scope).map(c=><option key={c.id} value={c.id} disabled={Boolean(c.needs)}>{c.config.name} · {c.config.model}{c.id===settings.default.connection_id?` · ${t('importAiDefault')}`:''}{c.needs?` · ${t(`importAiNeeds_${c.needs}`)}`:''}</option>)}
        </optgroup>)}</select></Field>
      {!offered.some(c=>!c.needs)&&<p>{t('importAiSetupFirst')}</p>}
      <details className="iw-details" data-ai-more-options open={optionsOpen} onToggle={event=>setOptionsOpen(event.currentTarget.open)}>
      <summary>{t('importAiMoreOptions')}</summary>
      <div className="import-ai-grid">
        <Field label={t('nativeImportCraft')}><select name="ai-craft" value={chosenCraft} onChange={e=>{setCraft(e.target.value);change();}}><option value="">{t('importAiChooseCraft')}</option>{['knitting','crochet'].map(c=><option key={c} value={c}>{t(`nativeCraft_${c}`)}</option>)}</select></Field>
        <Field label={t('language')}><select name="ai-language" value={language} onChange={e=>{setLanguage(e.target.value);change();}}>{['en','de','fr','es','hu','no'].map(c=><option value={c} key={c}>{new Intl.DisplayNames([uiLanguage],{type:'language'}).of(c)}</option>)}</select></Field>
        <Field label={t('nativeImportTerms')}><select name="ai-terms" value={terminology} onChange={e=>{setTerms(e.target.value);change();}}>{['unknown','us','uk'].map(c=><option value={c} key={c}>{t(`nativeTerms_${c}`)}</option>)}</select></Field>
        <Field label={t('importAiFirstPage')}><input name="ai-first-page" type="number" min={1} max={pages} value={first} onChange={e=>{setFirst(e.target.value);setFirstPassage('1');change();}}/></Field>
        <Field label={t('importAiLastPage')}><input name="ai-last-page" type="number" min={1} max={pages} value={last} onChange={e=>{setLast(e.target.value);setFirstPassage('1');change();}}/></Field>
        <Field label={t('importAiFirstPassage')}><input name="ai-first-passage" type="number" min={1} max={2000} value={firstPassage} onChange={e=>{setFirstPassage(e.target.value);change();}}/></Field>
        <Field label={t('importAiPassageCount')}><input name="ai-passage-count" type="number" min={1} max={32} value={passageCount} onChange={e=>{setPassageCount(e.target.value);change();}}/></Field>
      </div></details>{!includeImages&&<p>{t('importAiTextOnly')}</p>}
      <p>{t('importAiBatchHint')}</p>
      <label className="import-ai-check"><input name="ai-page-labels" type="checkbox" checked={includeLabels} onChange={e=>{setIncludeLabels(e.target.checked);setFirstPassage('1');change();}}/>{t('importAiIncludePageLabels')}</label>
      {canImages&&<>
        <label className="import-ai-check"><input name="ai-include-images" type="checkbox" checked={includeImages} onChange={e=>{
          setIncludeImages(e.target.checked);if(e.target.checked&&!imageViews.length)setImageViews([{page:Number(first)||1,crop:[0,0,1,1]}]);change();
        }}/>{t('importAiIncludeImages')}</label>
        {includeImages&&<>
          <p>{t('importAiImagesHelp')}</p>
          {imageViews.map((view,i)=><SourceAreaPicker key={i} sourceKey={extraction} loadPage={loadSourcePage} value={view} pages={pages} index={i} t={t}
            onChange={v=>{setImageViews(now=>now.map((old,n)=>n===i?v:old));change();}}
            onRemove={()=>{if(imageViews.length===1)setIncludeImages(false);setImageViews(now=>now.filter((_,n)=>n!==i));change();}}/>)}
          <button type="button" className="project-button" disabled={imageViews.length>=4} onClick={()=>{
            setImageViews(now=>[...now,{page:Math.min(pages,(now.at(-1)?.page??0)+1),crop:[0,0,1,1]}]);change();
          }}>{t('importAiAddImage')}</button>
        </>}
      </>}
    </>:<p>{t('loading')}</p>}
    </div>
  </FormDialog>;
}
