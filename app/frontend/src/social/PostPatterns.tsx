import {useState} from 'react';
import {Download,BookOpen} from 'lucide-react';
import {useApp} from '../projects/app.ts';
import {isCurrent} from '../offline/visit.ts';
import {fetchFile} from '../projects/api.ts';
import {FormDialog} from '../stash/parts.tsx';
import PatternText from '../library/PatternText.tsx';
import type {PostPattern} from './api.ts';
import '../library/folders.css';

export default function PostPatterns({post,patterns,guest=false}:{post:string;patterns?:PostPattern[];guest?:boolean}){
 const {t,visit}=useApp();
 const [error,setError]=useState(''),[busy,setBusy]=useState(false),[text,setText]=useState<{title:string;content:string;format:'plain'|'gfm-v1'}|null>(null);
 if(!patterns?.length)return null;
 const open=async(pattern:PostPattern,file:PostPattern['files'][number],read=false)=>{
  setBusy(true);setError('');try{
   const path=`${guest?'/public':''}/social/posts/${encodeURIComponent(post)}/patterns/${encodeURIComponent(pattern.id)}/files/${encodeURIComponent(file.id)}`;
   const found=await fetchFile(path);
   if(!isCurrent(visit))return;
   if(read){const content=await found.data.text();if(isCurrent(visit))setText({title:pattern.title,content,format:file.media_type==='text/markdown'?'gfm-v1':'plain'});return;}
   const address=URL.createObjectURL(found.data),link=document.createElement('a');link.href=address;link.download=found.name||file.filename;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(address),60_000);
  }catch{if(isCurrent(visit))setError(t('postPatternUnavailable'));}finally{if(isCurrent(visit))setBusy(false);}
 };
 return <section className="post-patterns" aria-label={t('postPatterns')} data-post-patterns>
  {patterns.map(pattern=><article key={pattern.id}><h3>{pattern.title}</h3>
   <div className="pattern-folder-toolbar">{pattern.files.map(file=><div key={file.id}>
    {file.media_type.startsWith('text/')&&<button type="button" className="project-button" disabled={busy} onClick={()=>void open(pattern,file,true)}><BookOpen size={17}/>{t('postPatternRead')}</button>}
    <button type="button" className="project-button" disabled={busy} onClick={()=>void open(pattern,file)}><Download size={17}/>{file.filename}</button>
   </div>)}</div>
   {pattern.credit.length>0&&<details><summary>{t('postPatternCredits')}</summary>{pattern.credit.map((credit,i)=><div key={i}>
    {['title','by','attribution','permission','terms_name','terms','conditions'].map(key=>typeof credit[key]==='string'&&credit[key]?<p key={key}>{String(credit[key])}</p>:null)}
   </div>)}</details>}
  </article>)}
  {error&&<p role="alert" className="project-error">{error}</p>}
  {text&&<FormDialog title={text.title} t={t} wide onClose={()=>setText(null)}><PatternText content={text.content} format={text.format}/></FormDialog>}
 </section>;
}
