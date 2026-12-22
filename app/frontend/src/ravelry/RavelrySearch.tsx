import {useEffect,useRef,useState} from 'react';
import {ExternalLink,Search} from 'lucide-react';
import {useApp} from '../projects/app.ts';
import {request} from '../projects/api.ts';
import {fill} from '../projects/text.ts';
import {isCurrent} from '../offline/visit.ts';
import {Field,FormDialog} from '../stash/parts.tsx';
import {errorText} from './errors.ts';
import './ravelry.css';

interface Item {id:number;name:string;credit:string;url:string;free?:boolean|null;weight?:string;grams?:number|null;yardage?:number|null}
interface Result {kind:string;items:Item[];page:number;pages:number;total:number;cached:boolean}

const details=(t:(key:string)=>string,item:Item)=>[item.free===true?t('ravelryFree'):'',item.weight??'',
 item.yardage!=null?fill(t('ravelryYards'),{n:item.yardage}):'',item.grams!=null?fill(t('ravelryGrams'),{n:item.grams}):''].filter(Boolean).join(' · ');

function SearchDialog({onClose}:{onClose:()=>void}){
 const {t,visit}=useApp();const [kind,setKind]=useState('patterns'),[query,setQuery]=useState('');
 const [result,setResult]=useState<Result|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const turn=useRef(0);useEffect(()=>()=>{turn.current++;},[]);
 const search=async(page=1)=>{
  const ticket=++turn.current;setBusy(true);setError('');
  try{
   const answer=await request<Result>('POST','/integrations/ravelry/search',{kind,query,page});   // the words stay out of addresses and logs
   if(isCurrent(visit)&&turn.current===ticket)setResult(answer);
  }catch(problem){if(isCurrent(visit)&&turn.current===ticket)setError(errorText(t,problem));}
  finally{if(isCurrent(visit)&&turn.current===ticket)setBusy(false);}
 };
 return <FormDialog title={t('ravelryDiscover')} t={t} busy={busy} error={error} onClose={onClose} onSubmit={()=>void search()} action={t('search')}>
  <p className="project-hint">{t('ravelrySearchIntro')}</p>
  <Field label={t('ravelryLookingFor')}><select value={kind} onChange={event=>{setKind(event.target.value);setResult(null);}}>
   <option value="patterns">{t('tabRecipes')}</option><option value="yarns">{t('ravelryYarns')}</option></select></Field>
  <Field label={t('search')}><input type="search" autoFocus value={query} maxLength={200} onChange={event=>{setQuery(event.target.value);setResult(null);}}/></Field>
  {result&&<section aria-live="polite" className="ravelry-results">
   {!result.items.length&&<p>{t('noResults')}</p>}
   {result.items.map(item=><article key={item.id}>
    <h3>{item.name}</h3>
    {item.credit&&<p>{item.credit}</p>}
    {details(t,item)&&<p className="project-hint">{details(t,item)}</p>}
    <a href={item.url} target="_blank" rel="noreferrer" aria-label={fill(t('ravelryOpenNamed'),{name:item.name})}>{t('ravelryOpen')}<ExternalLink size={16} aria-hidden="true"/></a>
   </article>)}
   {!!result.items.length&&<p className="project-hint">{t('ravelryAttribution')}</p>}
   {result.pages>1&&<nav aria-label={t('ravelryPages')}>
    <button type="button" className="project-button" disabled={busy||result.page<=1} onClick={()=>void search(result.page-1)}>{t('previousPage')}</button>
    <span>{fill(t('ravelryPageOf'),{page:result.page,pages:result.pages})}</span>
    <button type="button" className="project-button" disabled={busy||result.page>=Math.min(result.pages,1000)} onClick={()=>void search(result.page+1)}>{t('nextPage')}</button>
   </nav>}
  </section>}
 </FormDialog>;
}

export default function RavelrySearch(){
 const {t,visit}=useApp();const [enabled,setEnabled]=useState(false),[open,setOpen]=useState(false);
 useEffect(()=>{let active=true;request<{enabled:boolean}>('GET','/integrations/ravelry').then(value=>{if(active)setEnabled(value.enabled);},()=>undefined);return()=>{active=false;};},[visit]);
 if(!enabled)return null;
 return <div className="ravelry-discover">
  <button type="button" className="project-button" onClick={()=>setOpen(true)}><Search size={18}/>{t('ravelryDiscover')}</button>
  {open&&<SearchDialog onClose={()=>setOpen(false)}/>}
 </div>;
}
