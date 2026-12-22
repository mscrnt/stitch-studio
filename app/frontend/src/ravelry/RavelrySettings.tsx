import {useEffect,useState} from 'react';
import {useApp} from '../projects/app.ts';
import {ApiError,request} from '../projects/api.ts';
import {isCurrent} from '../offline/visit.ts';
import {Field} from '../stash/parts.tsx';
import {errorText} from './errors.ts';
import './ravelry.css';

interface Settings {version:number;enabled:boolean;username:string;credentials_set:boolean;ttl_minutes:number}
type Action='save'|'test'|'clear'|'remove';

export default function RavelrySettings(){
 const {t,visit}=useApp();
 const [saved,setSaved]=useState<Settings|null>(null),[form,setForm]=useState<Settings|null>(null);
 const [password,setPassword]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[removing,setRemoving]=useState(false);
 const show=(value:Settings)=>{setSaved(value);setForm(value);setPassword('');setRemoving(false);};
 useEffect(()=>{let active=true;request<Settings>('GET','/admin/integrations/ravelry').then(value=>{if(active)show(value);},()=>{if(active)setError(t('ravelryUnavailable'));});return()=>{active=false;};},[visit]);
 const run=async(action:Action)=>{
  if(!form||!saved)return;
  setBusy(true);setError('');setNotice('');
  try{
   if(action==='save'){
    const result=await request<Settings>('PUT','/admin/integrations/ravelry',{version:form.version,enabled:form.enabled,username:form.username,password,ttl_minutes:form.ttl_minutes});
    if(isCurrent(visit)){show(result);setNotice(t('ravelrySaved'));}
   }else if(action==='remove'){
    const result=await request<Settings>('PUT','/admin/integrations/ravelry',{version:saved.version,remove:true});
    if(isCurrent(visit)){show(result);setNotice(t('ravelryRemoved'));}
   }else if(action==='clear'){
    const result=await request<Settings>('DELETE','/admin/integrations/ravelry/cache');if(isCurrent(visit)){show(result);setNotice(t('ravelryCleared'));}
   }else{
    await request('POST','/admin/integrations/ravelry/test');if(isCurrent(visit))setNotice(t(saved.enabled?'ravelryConnected':'ravelryConnectedOff'));
   }
  }catch(problem){if(isCurrent(visit)){
   setError(errorText(t,problem));
   if(problem instanceof ApiError&&problem.code==='ravelry_settings_changed'&&problem.current)show(problem.current as Settings);
  }}finally{if(isCurrent(visit))setBusy(false);}
 };
 const dirty=!!password||JSON.stringify(form)!==JSON.stringify(saved);
 return <section className="settings-section" data-ravelry-settings>
  <h3 className="section-heading">{t('ravelryTitle')}</h3>
  <p className="project-hint">{t('ravelrySetupIntro')}</p>
  <details className="ravelry-about"><summary>{t('ravelryKindsTitle')}</summary>
   <p>{t('ravelryKindsBasic')}</p><p>{t('ravelryKindsOAuth')}</p><p>{t('ravelryKindsStored')}</p>
  </details>
  <p><a href="https://www.ravelry.com/pro/developer" target="_blank" rel="noreferrer">{t('ravelryGetKey')}</a></p>
  {form?<form onSubmit={event=>{event.preventDefault();if(dirty&&!busy)void run('save');}}>
   <fieldset disabled={busy} className="stash-fieldset">
    <label className="access-choice"><input type="checkbox" checked={form.enabled} onChange={event=>setForm({...form,enabled:event.target.checked})}/><span>{t('ravelryEnable')}</span></label>
    <Field label={t('ravelryUsername')}><input autoComplete="off" maxLength={256} value={form.username} onChange={event=>setForm({...form,username:event.target.value})}/></Field>
    <Field label={t('ravelryPassword')} hint={form.credentials_set?t('ravelryPasswordSaved'):undefined}>
     <input type="password" autoComplete="new-password" maxLength={2048} value={password} onChange={event=>setPassword(event.target.value)}/></Field>
    <details><summary>{t('ravelryCacheOptions')}</summary>
     <Field label={t('ravelryCacheMinutes')} hint={t('ravelryCacheHint')}><input type="number" min={0} max={1440} step={1} value={form.ttl_minutes} onChange={event=>setForm({...form,ttl_minutes:Number(event.target.value)})}/></Field>
     <button type="button" className="project-button" disabled={dirty} onClick={()=>void run('clear')}>{t('ravelryClear')}</button>
    </details>
    <div className="household-actions">
     <button type="submit" className="project-button project-button--main" disabled={!dirty}>{t(busy?'saving':'saveChanges')}</button>
     <button type="button" className="project-button" disabled={dirty||!saved?.credentials_set} onClick={()=>void run('test')}>{t('ravelryTest')}</button>
     {saved?.credentials_set&&!removing&&<button type="button" className="project-button" disabled={dirty} onClick={()=>setRemoving(true)}>{t('ravelryRemove')}</button>}
    </div>
    {removing&&<div role="group" aria-label={t('ravelryRemove')} className="ravelry-remove">
     <p>{t('ravelryRemoveConfirm')}</p>
     <div className="household-actions">
      <button type="button" className="project-button" onClick={()=>void run('remove')}>{t('ravelryRemove')}</button>
      <button type="button" className="project-button" onClick={()=>setRemoving(false)}>{t('cancel')}</button>
     </div>
    </div>}
   </fieldset>
  </form>:!error&&<p>{t('loading')}</p>}
  {error&&<p role="alert" className="project-error">{error}</p>}
  {notice&&<p role="status" className="status-success">{notice}</p>}
 </section>;
}
