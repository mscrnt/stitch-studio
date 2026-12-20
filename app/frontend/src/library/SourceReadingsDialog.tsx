import {useCallback,useEffect,useRef,useState} from 'react';
import {useApp} from '../projects/app.ts';
import {isCurrent} from '../offline/visit.ts';
import {ApiError,newId} from '../projects/api.ts';
import {fill} from '../projects/text.ts';
import {Field,FormDialog} from '../stash/parts.tsx';
import SourceAreaPicker,{type SourceArea} from './SourceAreaPicker.tsx';
import {figurePicture,saveDraft,sourceReadings,type DocumentAnswer,type SourceReadings} from './native.ts';
import {withSourceReadings} from './sourceReadings.ts';
import '../ai-import/import-ai.css';

export default function SourceReadingsDialog({base,onClose,onSaved}:{base:DocumentAnswer;onClose:()=>void;onSaved:()=>void}){
  const {t,visit}=useApp();const pages=base.document.source.pages.length;
  const [views,setViews]=useState<SourceArea[]>([{page:1,crop:[0,0,1,1]}]);
  const [first,setFirst]=useState('1'),[last,setLast]=useState(String(pages));
  const [preview,setPreview]=useState<SourceReadings|null>(null),[selected,setSelected]=useState<string[]>([]);
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  const alive=useRef(true),generation=useRef(0),operation=useRef(newId());
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
  const loadPage=useCallback((page:number)=>figurePicture(base.draft.id,page),[base.draft.id]);
  const current=()=>alive.current&&isCurrent(visit);
  const message=(problem:unknown)=>{
    const code=problem instanceof ApiError?problem.code:'';
    if(['stale_draft','draft_approved','native_draft_not_found','draft_not_open'].includes(code))return t('sourceReadingsChanged');
    return t(code==='source_readings_large'?'sourceReadingsTooLarge':code==='source_readings_unavailable'?'sourceReadingsUnavailable':
      ['source_readings_choices','invalid_request'].includes(code)?'sourceReadingsChoices':'sourceReadingsFailed');
  };
  const change=()=>{generation.current++;setPreview(null);setSelected([]);setError('');operation.current=newId();};
  const valid=Number.isInteger(Number(first))&&Number.isInteger(Number(last))&&Number(first)>=1&&Number(first)<=Number(last)&&Number(last)<=pages
    &&views.length>0&&views.every(v=>Number.isInteger(v.page)&&v.page>=1&&v.page<=pages&&v.crop.every(Number.isFinite)
      &&v.crop[0]>=0&&v.crop[1]>=0&&v.crop[2]<=1&&v.crop[3]<=1&&v.crop[0]<v.crop[2]&&v.crop[1]<v.crop[3]);
  const read=async()=>{
    if(!valid)return;const ticket=++generation.current;setBusy(true);setError('');
    try{
      const found=await sourceReadings(base,{image_views:views,pages:Array.from({length:Number(last)-Number(first)+1},(_,i)=>Number(first)+i)});
      if(current()&&ticket===generation.current){
        if(found.version!==base.version||found.document_sha256!==base.document_sha256)throw new Error('changed source');
        setPreview(found);setSelected([]);operation.current=newId();
      }
    }catch(problem){if(current()&&ticket===generation.current)setError(message(problem));}
    finally{if(current())setBusy(false);}
  };
  const save=async()=>{
    if(!preview||!selected.length)return;setBusy(true);setError('');
    const chosen=preview.readings.filter(r=>selected.includes(r.id));
    try{
      const review=withSourceReadings(base.document.review,chosen);
      await saveDraft(base.draft.id,{operation_id:operation.current,base_version:base.version,base_sha256:base.document_sha256,review});
      if(current())onSaved();
    }catch(problem){if(current())setError(message(problem));}
    finally{if(current())setBusy(false);}
  };
  return <FormDialog t={t} title={t('sourceReadingsTitle')} wide busy={busy} error={error} dirty={selected.length>0} onClose={onClose}
    action={preview?(preview.readings.length?t('sourceReadingsUse'):undefined):t('sourceReadingsPreview')}
    disabled={busy||(preview?!selected.length:!valid)} onSubmit={()=>void(preview?save():read())}>
    <div className="import-ai-content" data-source-readings>
      <p>{t('sourceReadingsLocal')}</p><p>{t('sourceReadingsHint')}</p>
      {preview?<>
        <p>{fill(t('sourceReadingsFound'),{n:preview.readings.length})}</p>
        {!!preview.edited_kept&&<p role="note">{t('sourceReadingsEditedKept')}</p>}
        <div className="import-ai-images">{preview.images.map((image,i)=><figure key={i}>
          <img src={`data:image/png;base64,${image.image.base64}`} alt={fill(t('importAiImageNumber'),{n:i+1})}/>
          <figcaption>{fill(t('readerSourcePage'),{n:image.page})}</figcaption>
          {image.context&&<details><summary>{t('importAiImageText')}</summary>
            {image.context.status==='text'?<ul>{image.context.lines.map(line=><li key={line.id}>{line.text}</li>)}</ul>:
              <p>{t('sourceReadingsContextMissing')}</p>}
            {image.context.truncated&&<p>{t('sourceReadingsPartial')}</p>}
          </details>}
        </figure>)}</div>
        {!preview.readings.length&&<p role="status" data-source-readings-empty>{t('sourceReadingsNoReadings')}</p>}
        {preview.readings.map(reading=><article key={reading.id} className="import-ai-card" data-source-reading={reading.id}>
          <h4>{t(reading.unchecked?'importAiInterpretedWork':'importAiSourceBuilt')}</h4>
          <p>{t('importAiOriginalWording')} · {reading.page}</p><p className="import-ai-source">{reading.original}</p>
          {reading.current!==reading.original&&<p className="import-ai-source">{reading.current}</p>}
          <p>{t('importAiSuggestedWording')}</p><p className="import-ai-source">{reading.text}</p>
          {reading.unchecked&&<p role="note" data-source-interpreted>{t('importAiInterpretedUnchecked')}</p>}
          <label className="import-ai-check"><input type="checkbox" disabled={busy} checked={selected.includes(reading.id)} onChange={event=>{
            setSelected(old=>event.target.checked?[...old,reading.id]:old.filter(id=>id!==reading.id));operation.current=newId();
          }}/>{t('importAiChooseSuggestion')}</label>
        </article>)}
        <button type="button" className="project-button" disabled={busy} onClick={change}>{t('sourceReadingsChangeArea')}</button>
      </>:<>
        <p>{t('sourceReadingsChooseArea')}</p>
        {views.map((value,index)=><SourceAreaPicker key={index} sourceKey={base.draft.id} loadPage={loadPage} value={value} pages={pages} index={index} t={t}
          onChange={view=>{setViews(old=>old.map((v,i)=>i===index?view:v));change();}}
          onRemove={()=>{setViews(old=>old.filter((_,i)=>i!==index));change();}}/>)}
        <button type="button" className="project-button" disabled={views.length>=4||busy} onClick={()=>{
          setViews(old=>[...old,{page:Math.min(pages,(old.at(-1)?.page??0)+1),crop:[0,0,1,1]}]);change();
        }}>{t('importAiAddImage')}</button>
        <div className="import-ai-grid">
          <Field label={t('sourceReadingsFirstPage')}><input name="source-first-page" type="number" min={1} max={pages} value={first} onChange={e=>{setFirst(e.target.value);change();}}/></Field>
          <Field label={t('sourceReadingsLastPage')}><input name="source-last-page" type="number" min={1} max={pages} value={last} onChange={e=>{setLast(e.target.value);change();}}/></Field>
        </div>
        {busy&&<p role="status">{t('loading')}</p>}
      </>}
    </div>
  </FormDialog>;
}
