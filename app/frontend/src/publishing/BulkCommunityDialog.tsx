import {useEffect,useRef,useState} from 'react';
import {Check,X} from 'lucide-react';
import {useApp} from '../projects/app.ts';
import {newId} from '../projects/api.ts';
import {isCurrent} from '../offline/visit.ts';
import {fill} from '../projects/text.ts';
import {FormDialog} from '../stash/parts.tsx';
import {fetchRecipe} from '../utils/api.js';
import {selectedPatterns} from '../library/folders.ts';
import {check,preview,submit,mine,explain,isUnsure,type Choices} from './api.ts';
import {publicationDefaults} from './defaults.ts';
import './publishing.css';

type Item={id:string;title:string;state:'ready'|'sent'|'failed';error?:string};
type Prepared={operation:string;expect:string;choices:Choices};

/** Independent, replay-safe submissions: a failure never hides earlier successes. */
export default function BulkCommunityDialog({ids,onClose,onSent}:{ids:string[];onClose:()=>void;onSent:()=>void}){
 const {t,user,language,visit}=useApp();
 const [items,setItems]=useState<Item[]>([]),[loading,setLoading]=useState(true),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const [uncertain,setUncertain]=useState(false);
 const prepared=useRef(new Map<string,Prepared>()),sent=useRef(new Set<string>());
 useEffect(()=>{
  let alive=true;
  Promise.all([selectedPatterns(ids),mine()]).then(([found,existing])=>{
   if(!alive||!isCurrent(visit))return;
   const pending=new Set(existing.submissions.filter(item=>item.state==='pending').map(item=>item.recipe_id));
   found.forEach(item=>{if(pending.has(item.id))sent.current.add(item.id);});
   setItems(found.map(item=>({...item,state:sent.current.has(item.id)?'sent':'ready'})));setLoading(false);
  },()=>{if(alive&&isCurrent(visit)){setError(t('publishLoadFailed'));setLoading(false);}});
  return()=>{alive=false;};
 },[visit]);
 const update=(id:string,change:Partial<Item>)=>setItems(now=>now.map(item=>item.id===id?{...item,...change}:item));
 const send=async()=>{
  if(busy)return;
  setBusy(true);setError('');setUncertain(false);
  try{
   for(const item of items){
    if(sent.current.has(item.id))continue;
    try{
     let ready=prepared.current.get(item.id);
     if(!ready){
      const [authority,pattern]=await Promise.all([check({recipe:item.id}),fetchRecipe(item.id)]);
      if(!isCurrent(visit))return;
      if(authority.basis!=='unknown'&&!authority.publish){update(item.id,{state:'failed',error:t('publishError_publication_not_permitted')});continue;}
      const defaults=publicationDefaults(pattern,user.username,language,t);
      const {basis,statement,...details}=defaults;
      const choices:Choices={recipe:item.id,...details,...(authority.basis==='unknown'?{basis,statement}:{})};
      const shown=await preview(choices);
      if(!isCurrent(visit))return;
      ready={operation:newId(),expect:shown.expect,choices};prepared.current.set(item.id,ready);
     }
     await submit(ready.operation,ready.expect,ready.choices);
     if(!isCurrent(visit))return;
     sent.current.add(item.id);update(item.id,{state:'sent',error:undefined});
    }catch(problem){
     if(!isCurrent(visit))return;
     update(item.id,{state:'failed',error:explain(problem,t)});
     if(isUnsure(problem)){setUncertain(true);break;}
     prepared.current.delete(item.id);
     if((problem as {code?:string}).code==='submission_limit')break;
    }
   }
  }finally{if(isCurrent(visit))setBusy(false);}
 };
 const count=items.filter(item=>item.state==='sent').length,done=items.length>0&&count===items.length;
 return <FormDialog title={t('publishSimpleTitle')} t={t} action={t(done?'close':count?'publishBulkContinue':'publishSimpleSend')}
  wide busy={busy} unsure={uncertain} dirty={uncertain} error={error} disabled={loading||items.length===0} done={done}
  onClose={()=>{if(count)onSent();else onClose();}} onSubmit={()=>{if(done)onSent();else void send();}}>
  <p>{fill(t('publishBulkIntro'),{n:items.length})}</p>
  <p className="project-hint" data-sharing-reminder>{t('sharingReminder')}</p>
  {loading&&<p role="status">{t('loading')}</p>}
  {count>0&&<p role="status" data-bulk-published>{fill(t('publishBulkProgress'),{n:count,total:items.length})}</p>}
  <ul className="publish-list" data-bulk-community>{items.map(item=><li key={item.id} data-community-item={item.id} data-state={item.state}>
   <div className="publish-row"><span>{item.title.replace(/_/g,' ')}</span>
    {item.state==='sent'?<Check size={20} aria-label={t('publishBulkSent')}/>:<button type="button" className="project-icon-button" disabled={busy}
     aria-label={fill(t('folderRemoveSelection'),{name:item.title})} onClick={()=>setItems(now=>now.filter(row=>row.id!==item.id))}><X size={18}/></button>}
   </div>{item.error&&<p role="status">{item.error}</p>}
  </li>)}</ul>
 </FormDialog>;
}
