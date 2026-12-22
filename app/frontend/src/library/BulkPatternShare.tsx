import {useEffect,useRef,useState} from 'react';
import {X} from 'lucide-react';
import {useApp} from '../projects/app.ts';
import {isCurrent} from '../offline/visit.ts';
import {newId} from '../projects/api.ts';
import {Field,FormDialog} from '../stash/parts.tsx';
import {fill} from '../projects/text.ts';
import {selectedPatterns} from './folders.ts';
import {preview,share,isUnsure,explain as shareExplain,type Choice,type Basis} from '../sharing/api.ts';
import {mine,saveProfile,type Mine,type PatternChoice} from '../social/api.ts';
import Composer from '../social/Composer.tsx';

interface Picked {id:string;title:string;basis:'unknown'|'own_work'|'permitted';statement:string;inherited:boolean}
export default function BulkPatternShare({ids,mode,onClose,onShared}:{ids:string[];mode:'post'|'direct';onClose:()=>void;onShared:()=>void}){
 const {t,visit}=useApp();
 const [items,setItems]=useState<Picked[]>([]),[loading,setLoading]=useState(true),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const [recipient,setRecipient]=useState(''),[copy,setCopy]=useState(false),[me,setMe]=useState<Mine|null>(null),[composing,setComposing]=useState(false);
 const [uncertain,setUncertain]=useState(false);
 const [looked,setLooked]=useState<{item:Picked;choice:Choice;expect:number|string;files:string[]}[]|null>(null),[sent,setSent]=useState<string[]>([]);
 const operations=useRef(new Map<string,string>());
 useEffect(()=>{let alive=true;selectedPatterns(ids).then(async found=>{
  const profile=mode==='post'?await mine():null;if(!alive||!isCurrent(visit))return;
  setItems(found.map(row=>({id:row.id,title:row.title,basis:'unknown',statement:'',inherited:false})));setMe(profile);setLoading(false);
 }).catch(()=>{if(alive&&isCurrent(visit)){setLoading(false);setError(t('projectActionFailed'));}});return()=>{alive=false;};},[visit]);
 const changed=()=>{setLooked(null);operations.current.clear();setError('');};
 const update=(id:string,fields:Partial<Picked>)=>{setItems(now=>now.map(item=>item.id===id?{...item,...fields}:item));changed();};
 const choices:PatternChoice[]=items.map(item=>({recipe_id:item.id,...(!item.inherited&&item.basis!=='unknown'?{basis:item.basis,statement:item.statement}:{})}));
 const submit=async()=>{
  setBusy(true);setError('');
  try{
   if(mode==='post'){
    let profile=me;if(!profile?.profile)profile=await saveProfile({version:0,preferred_name:null,bio:'',visibility:'members'});
    if(isCurrent(visit)){setMe(profile);setComposing(true);}return;
   }
   let ready=looked;
   if(!ready){
    const result=[];
    for(const item of items){
     const choice:Choice={kind:'pattern',id:item.id,recipient:recipient.trim(),rights:{copy,derive:false,republish:false,publish:false},
      ...(!item.inherited&&item.basis!=='unknown'?{basis:item.basis as Basis,statement:item.statement}:{})};
     const answer=await preview(choice);if(!isCurrent(visit))return;
     result.push({item,choice,expect:answer.expect,files:answer.shown.pattern?.files.map(file=>file.filename)??[]});
    }
    setLooked(result);ready=result;
   }
   for(const item of ready){
    if(sent.includes(item.item.id))continue;
    let operation=operations.current.get(item.item.id);if(!operation){operation=newId();operations.current.set(item.item.id,operation);}
    await share(operation,item.expect,item.choice);if(!isCurrent(visit))return;
    setSent(now=>[...now,item.item.id]);
   }
   if(isCurrent(visit))onShared();
  }catch(problem){if(isCurrent(visit)){setUncertain(isUnsure(problem));setError(shareExplain(problem,t));}}finally{if(isCurrent(visit))setBusy(false);}
 };
 if(composing&&me)return <Composer me={me} patternChoices={choices} patternTitles={items.map(item=>item.title)} onClose={onClose} onPosted={onShared}/>;
 const invalid=loading||items.length===0||items.length>8||(mode==='direct'&&!recipient.trim())||items.some(item=>!item.inherited&&item.basis==='permitted'&&!item.statement.trim());
 return <FormDialog title={t(mode==='post'?'folderPost':'folderSend')} action={t(mode==='post'?'continue':'folderSendNow')} t={t}
  busy={busy} unsure={uncertain} dirty={!!looked} error={error} disabled={invalid} onClose={onClose} onSubmit={()=>void submit()} wide>
  <p className="project-hint" data-sharing-reminder>{t('sharingReminder')}</p>{loading&&<p role="status">{t('loading')}</p>}
  {items.length>8&&<p role="status">{t('folderShareLimit')}</p>}
  {!me?.profile&&mode==='post'&&<p>{t('folderProfileHint')}</p>}
  {sent.length>0&&<p role="status">{fill(t('folderSentProgress'),{n:sent.length,total:items.length})}</p>}
  <fieldset disabled={busy||sent.length>0} className="shared-choices">
   {mode==='direct'&&<><Field label={t('shareRecipient')}><input value={recipient} onChange={event=>{setRecipient(event.target.value);changed();}} autoComplete="off"/></Field>
    </>}
   <details className="sharing-options"><summary>{t('sharingMoreOptions')}</summary>
   {mode==='direct'&&<label className="project-check"><input type="checkbox" checked={copy} onChange={event=>{setCopy(event.target.checked);changed();}}/>{t('folderAllowCopy')}</label>}
   <div className="bulk-pattern-list">{items.map(item=><article key={item.id}><header><strong>{item.title}</strong>
    <button type="button" className="project-icon-button" aria-label={fill(t('folderRemoveSelection'),{name:item.title})} onClick={()=>{setItems(now=>now.filter(row=>row.id!==item.id));changed();}}><X size={18}/></button></header>
    {!item.inherited&&<><Field label={t('folderPermission')}><select value={item.basis} onChange={event=>update(item.id,{basis:event.target.value as Picked['basis']})}>
     {(['unknown','own_work','permitted'] as const).map(basis=><option key={basis} value={basis}>{t('shareBasis_'+basis)}</option>)}
    </select></Field>{item.basis==='permitted'&&<Field label={t('shareStatementPermitted')}><textarea value={item.statement} maxLength={1000} onChange={event=>update(item.id,{statement:event.target.value})}/></Field>}</>}
    {looked?.find(row=>row.item.id===item.id)?.files.map((file,i)=><p key={i} className="project-hint">{file}</p>)}
   </article>)}</div></details>
   <ul className="sharing-selected">{items.map(item=><li key={item.id}>{item.title.replace(/_/g,' ')}</li>)}</ul>
  </fieldset>
 </FormDialog>;
}
