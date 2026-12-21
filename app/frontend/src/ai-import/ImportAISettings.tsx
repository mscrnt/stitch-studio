/** Private import connections, explicit server funding and exact entered rates. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Plus, Pencil, Trash2, Download } from 'lucide-react';
import { isCurrent } from '../offline/visit.ts';
import { useApp } from '../projects/app.ts';
import { ApiError, newId } from '../projects/api.ts';
import { Field, FormDialog, plain } from '../stash/parts.tsx';
import * as api from './api.ts';
import { errorText } from './errors.ts';
import UsagePanel from './UsagePanel.tsx';
import './import-ai.css';

function ConnectionForm({ item, scope, allowLocal, onClose, onSaved }: { item?: api.Connection; scope: api.Connection['scope']; allowLocal:boolean; onClose:()=>void; onSaved:()=>Promise<void> }) {
  const { t,visit }=useApp();
  const [cfg,setCfg]=useState<api.Config & {enabled:boolean}>(()=> item ? {...item.config,enabled:item.enabled} : {
    name:'',provider:'openai_compatible',base_url:'',model:'',billing:'hosted',currency:'USD',input_rate:null,output_rate:null,
    rate_date:null,output_limit:4096,enabled:false,...(scope==='server'?{monthly_limit:'0',member_limit:'0',job_limit:'0'}:{})});
  const initial=useRef(JSON.stringify(cfg));
  const [key,setKey]=useState(''),[clear,setClear]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const operation=useRef(newId());
  const set=(name: keyof typeof cfg, value: unknown)=>{setCfg(now=>({...now,[name]:value}));operation.current=newId();setError('');};
  const save=async()=>{
    setBusy(true);setError('');
    const body={...cfg,input_rate:cfg.billing==='local'?null:cfg.input_rate===null?null:plain(cfg.input_rate),
      output_rate:cfg.billing==='local'?null:cfg.output_rate===null?null:plain(cfg.output_rate),rate_date:cfg.billing==='local'?null:cfg.rate_date};
    if(scope==='server') for(const field of ['monthly_limit','member_limit','job_limit'] as const) body[field]=plain(cfg[field]??'');
    const secret=clear?{api_key:null}:key?{api_key:key}:{};
    try {
      if(item) await api.change(item.id,operation.current,item.version,body,secret);
      else await api.create(operation.current,scope,body,secret);
      if(isCurrent(visit)){setKey('');await onSaved();if(isCurrent(visit))onClose();}
    }catch(problem){if(isCurrent(visit)){setError(errorText(t,problem));if(problem instanceof ApiError&&problem.code==='ai_settings_changed')await onSaved();}}
    finally{setBusy(false);}
  };
  const rate=(field:'input_rate'|'output_rate')=><Field label={t(`importAiField_${field}`)} hint={t('importAiRateHint')}>
    <input name={field} inputMode="decimal" value={cfg[field]??''} onChange={e=>set(field,e.target.value||null)} maxLength={20}/></Field>;
  return <FormDialog t={t} title={t(item?'importAiEdit':'importAiAdd')} action={t('save')} wide busy={busy} error={error}
    dirty={JSON.stringify(cfg)!==initial.current||Boolean(key)||clear} onClose={onClose} onSubmit={()=>void save()} disabled={!cfg.name.trim()||!cfg.base_url.trim()}>
    <p>{t(scope==='server'?'importAiServerHint':'importAiPersonalHint')}</p>
    {!allowLocal&&<p className="project-hint">{t('importAiError_ai_local_operator_only')}</p>}
    <div className="import-ai-grid">
      <Field label={t('importAiField_name')}><input name="name" autoFocus maxLength={80} value={cfg.name} onChange={e=>set('name',e.target.value)}/></Field>
      <Field label={t('importAiField_provider')}><select name="provider" value={cfg.provider} onChange={e=>{
        const provider=e.target.value as api.Config['provider'];setCfg(now=>({...now,provider,billing:provider==='ollama'?'local':'hosted',
          ...((provider==='anthropic'||(provider!=='openai_compatible'&&now.response_mode==='native_tools'))?{response_mode:'prompt' as const}:{}),
          ...(provider!=='openai_compatible'?{thinking:'default' as const}:{}),
          ...(provider==='ollama'?{input_rate:null,output_rate:null,rate_date:null}:{})}));operation.current=newId();
      }}>{(['openai_compatible','openai','anthropic',...(allowLocal?['ollama'] as const:[])] as const).map(provider=><option key={provider} value={provider}>{t(`importAiProvider_${provider}`)}</option>)}</select></Field>
      <Field label={t('importAiField_base_url')} hint={t('importAiAddressHint')}><input name="base_url" autoComplete="off" maxLength={2048} value={cfg.base_url} onChange={e=>set('base_url',e.target.value)}/></Field>
      <Field label={t('importAiField_model')} hint={t('importAiModelHint')}><input name="model" autoComplete="off" maxLength={200} value={cfg.model} onChange={e=>set('model',e.target.value)}/></Field>
      {cfg.provider!=='anthropic'&&<Field label={t('importAiField_response_mode')} hint={t(cfg.response_mode==='native_tools'?'importAiNativeHint':'importAiResponseHint')}>
        <select name="response_mode" value={cfg.response_mode??'prompt'} onChange={e=>set('response_mode',e.target.value)}>
          <option value="prompt">{t('importAiResponsePrompt')}</option><option value="json_schema">{t('importAiResponseSchema')}</option>
          {cfg.provider==='openai_compatible'&&<option value="native_tools">{t('importAiResponseNative')}</option>}
        </select></Field>}
      {cfg.provider==='openai_compatible'&&<Field label={t('importAiField_thinking')} hint={t('importAiThinkingHint')}>
        <select name="thinking" value={cfg.thinking??'default'} onChange={e=>set('thinking',e.target.value)}>
          {(['default','on','off'] as const).map(value=><option key={value} value={value}>{t(`importAiThinking_${value}`)}</option>)}
        </select></Field>}
      {allowLocal&&<Field label={t('importAiField_billing')}><select name="billing" value={cfg.billing} onChange={e=>set('billing',e.target.value)} disabled={cfg.provider!=='openai_compatible'}>
        <option value="hosted">{t('importAiHosted')}</option><option value="local">{t('importAiLocal')}</option></select></Field>}
      <Field label={t('importAiField_output_limit')} hint={t('importAiOutputHint')}><input name="output_limit" type="number" min={256} max={32768} value={cfg.output_limit} onChange={e=>set('output_limit',Number(e.target.value))}/></Field>
    </div>
    <Field label={t('importAiField_api_key')} hint={t(item?.key_set?'importAiKeyKeep':'importAiKeyHint')}>
      <input name="api_key" type="password" autoComplete="new-password" value={key} disabled={clear} maxLength={8192} onChange={e=>{setKey(e.target.value);operation.current=newId();}}/>
    </Field>
    {item?.key_set&&<label className="import-ai-check"><input type="checkbox" checked={clear} onChange={e=>{setClear(e.target.checked);operation.current=newId();}}/>{t('importAiKeyClear')}</label>}
    {cfg.billing==='hosted'&&<><p>{t('importAiRatesNotice')}</p><div className="import-ai-grid">
      <Field label={t('importAiField_currency')}><input name="currency" value={cfg.currency} maxLength={3} onChange={e=>set('currency',e.target.value.toUpperCase())}/></Field>
      <Field label={t('importAiField_rate_date')}><input name="rate_date" type="date" value={cfg.rate_date??''} onChange={e=>set('rate_date',e.target.value||null)}/></Field>
      {rate('input_rate')}{rate('output_rate')}
    </div></>}
    {scope==='server'&&cfg.billing==='hosted'&&<div className="import-ai-grid">{(['monthly_limit','member_limit','job_limit'] as const).map(field=><Field key={field} label={t(`importAiField_${field}`)} hint={t('importAiBudgetHint')}>
      <input name={field} inputMode="decimal" value={cfg[field]??''} maxLength={20} onChange={e=>set(field,e.target.value)}/></Field>)}</div>}
    <label className="import-ai-check"><input type="checkbox" checked={cfg.enabled} onChange={e=>set('enabled',e.target.checked)}/>{t('importAiEnabled')}</label>
    <p className="project-hint">{t('importAiSaveNotice')}</p>
  </FormDialog>;
}

function BudgetForm({ value,onClose,onSaved }: {value:api.Limits;onClose:()=>void;onSaved:()=>Promise<void>}) {
  const {t,visit}=useApp();const [form,setForm]=useState(value),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const operation=useRef(newId());
  return <FormDialog t={t} title={t('importAiBudget')} action={t('save')} busy={busy} error={error} dirty={JSON.stringify(form)!==JSON.stringify(value)} onClose={onClose} onSubmit={()=>void(async()=>{
    setBusy(true);setError('');try{await api.limits({...form,monthly_limit:plain(form.monthly_limit),job_limit:plain(form.job_limit)},operation.current);if(isCurrent(visit)){await onSaved();if(isCurrent(visit))onClose();}}
    catch(problem){if(isCurrent(visit)){setError(errorText(t,problem));if(problem instanceof ApiError&&problem.code==='ai_settings_changed')await onSaved();}}finally{setBusy(false);}
  })()}>
    <p>{t('importAiPersonalBudgetHint')}</p>
    {(['currency','monthly_limit','job_limit'] as const).map(field=><Field key={field} label={t(`importAiField_${field}`)} hint={field==='currency'?undefined:t('importAiBudgetHint')}>
      <input name={field} maxLength={field==='currency'?3:20} value={form[field]} inputMode={field==='currency'?'text':'decimal'} onChange={e=>{setForm({...form,[field]:field==='currency'?e.target.value.toUpperCase():e.target.value});operation.current=newId();}}/>
    </Field>)}
  </FormDialog>;
}

function PolicyForm({value,onClose,onSaved}:{value:api.Policy;onClose:()=>void;onSaved:()=>Promise<void>}) {
  const {t,visit}=useApp();const [text,setText]=useState(value.origins.join('\n')),[busy,setBusy]=useState(false),[error,setError]=useState('');const operation=useRef(newId());
  return <FormDialog t={t} title={t('importAiLocalServers')} action={t('save')} busy={busy} error={error} dirty={text!==value.origins.join('\n')} onClose={onClose} onSubmit={()=>void(async()=>{
    setBusy(true);setError('');try{await api.policy({version:value.version,origins:text.split('\n').map(x=>x.trim()).filter(Boolean)},operation.current);if(isCurrent(visit)){await onSaved();if(isCurrent(visit))onClose();}}
    catch(problem){if(isCurrent(visit)){setError(errorText(t,problem));if(problem instanceof ApiError&&problem.code==='ai_settings_changed')await onSaved();}}finally{setBusy(false);}
  })()}><Field label={t('importAiLocalServers')} hint={t('importAiLocalServersHint')}><textarea name="origins" rows={5} value={text} maxLength={9000} onChange={e=>{setText(e.target.value);operation.current=newId();}}/></Field></FormDialog>;
}

/** usage: false where My Account shows usage and costs as a section of its own. */
export default function ImportAISettings({mode='personal',onServerSettings,refreshKey=0,usage=true}:{mode?:'personal'|'server';onServerSettings?:()=>void;refreshKey?:number;usage?:boolean}) {
  const {t,visit,language,branding}=useApp();const [data,setData]=useState<api.Settings|null>(null),[error,setError]=useState('');
  const [edit,setEdit]=useState<{scope:api.Connection['scope'];item?:api.Connection}|null>(null),[budget,setBudget]=useState(false),[policy,setPolicy]=useState(false),[removal,setRemoval]=useState<api.Connection|null>(null);
  const [busy,setBusy]=useState(false);const sequence=useRef(0);const removeOp=useRef(newId());
  const defaultOp=useRef({key:'',operation:newId()});
  const personalOp=useRef({key:'',operation:newId()});
  const [pendingPersonal,setPendingPersonal]=useState<boolean|null>(null);
  const [pendingPreferences,setPendingPreferences]=useState<api.ImportPreferences|null>(null);
  const load=useCallback(async()=>{const ticket=++sequence.current;try{const next=await api.read();if(isCurrent(visit)&&ticket===sequence.current){setData(next);setError('');}}
    catch(problem){if(isCurrent(visit)&&ticket===sequence.current)setError(errorText(t,problem));}},[visit,language]);
  useEffect(()=>{setData(null);setEdit(null);setBudget(false);setPolicy(false);setRemoval(null);setPendingPersonal(null);setPendingPreferences(null);setBusy(false);},[visit]);
  useEffect(()=>{void load();return()=>{sequence.current++;};},[load,refreshKey]);
  useEffect(()=>{
    const visible=()=>{if(document.visibilityState==='visible')void load();};
    window.addEventListener('focus',visible);document.addEventListener('visibilitychange',visible);
    return()=>{window.removeEventListener('focus',visible);document.removeEventListener('visibilitychange',visible);};
  },[load]);
  const chooseDefault=async(target:string|null)=>{
    if(!data)return;const key=`${target}:${data.default.version}`;
    if(defaultOp.current.key!==key)defaultOp.current={key,operation:newId()};
    setBusy(true);setError('');try{await api.setDefault(target,data.default.version,defaultOp.current.operation);if(isCurrent(visit))await load();}
    catch(problem){if(isCurrent(visit))setError(errorText(t,problem));}finally{setBusy(false);}
  };
  const allowPersonal=pendingPersonal??(data?.local_policy.allow_personal!==false);
  const importPreferences=pendingPreferences??data?.preferences;
  const changePreferences=async(change:Partial<api.ImportPreferences>)=>{
    if(!data||!importPreferences)return;
    const wanted={...importPreferences,...change};setPendingPreferences(wanted);setBusy(true);setError('');
    try{await api.savePreferences(wanted);if(isCurrent(visit))await load();}
    catch(problem){if(isCurrent(visit)){await load();if(isCurrent(visit))setError(errorText(t,problem));}}
    finally{if(isCurrent(visit)){setPendingPreferences(null);setBusy(false);}}
  };
  const personalPolicy=async(allowed:boolean)=>{
    if(!data)return;
    const key=`${data.local_policy.version}:${allowed}`;
    if(personalOp.current.key!==key)personalOp.current={key,operation:newId()};
    setPendingPersonal(allowed);setBusy(true);setError('');
    try{await api.policy({...data.local_policy,allow_personal:allowed},personalOp.current.operation);if(isCurrent(visit))await load();}
    catch(problem){if(isCurrent(visit)){await load();if(isCurrent(visit))setError(errorText(t,problem));}}
    finally{if(isCurrent(visit)){setPendingPersonal(null);setBusy(false);}}
  };
  const card=(item:api.Connection,editable:boolean)=><article key={item.id} className="import-ai-card" data-import-ai-connection={item.id}>
    <h4>{item.config.name}</h4><p>{t(`importAiProvider_${item.config.provider}`)} · {item.config.model||t('importAiNoModel')}</p>
    <p className="import-ai-address">{item.config.base_url}</p>
    <p>{t(item.needs?`importAiNeeds_${item.needs}`:'importAiSaved')} · {t(item.tested?'importAiTextConfirmed':'importAiUntested')}</p>
    {item.id===data?.default.connection_id&&<p>{t('importAiDefault')}</p>}
    {editable&&<div className="import-ai-actions"><button className="project-button" type="button" disabled={item.scope==='personal'&&!allowPersonal} onClick={()=>setEdit({scope:item.scope,item})}><Pencil size={18}/>{t('edit')}</button>
      <button className="project-button" type="button" onClick={()=>{setRemoval(item);removeOp.current=newId();}}><Trash2 size={18}/>{t('remove')}</button>
      {item.scope==='server'&&<button className="project-button" type="button" disabled={busy} onClick={()=>void chooseDefault(item.id===data?.default.connection_id?null:item.id)}>{t(item.id===data?.default.connection_id?'importAiClearDefault':'importAiMakeDefault')}</button>}</div>}
  </article>;
  const server=mode==='server';
  if(server&&data&&!data.can_manage_server)return null;
  return <div className="settings-section import-ai-settings" data-import-ai-settings data-ai-settings-scope={mode}>
    <h3 className="section-heading">{t(server?'serverAiTitle':'importAiTitle')}</h3><p>{t(server?'serverAiIntro':'importAiIntro')}</p>
    {!branding.features?.ai && <p className="project-note" data-ai-setup-off>
      {t('serverAiOffSetup')} {data?.can_manage_server&&onServerSettings&&<button type="button" className="project-button" onClick={onServerSettings}>{t('serverSettings')}</button>}</p>}
    {error&&<p className="project-error" role="alert">{error} <button type="button" className="project-button" onClick={()=>void load()}>{t('saveRetryNow')}</button></p>}
    {!data?<p>{t('loading')}</p>:<>
      {!server&&importPreferences&&<section data-import-preferences>
        <h4>{t('importAutoTitle')}</h4>
        <label className="import-ai-check"><input type="checkbox" data-auto-ai checked={importPreferences.enabled} disabled={busy} onChange={event=>void changePreferences({enabled:event.target.checked})}/>{t('importAutoAi')}</label>
        <p className="project-hint">{t('importAutoHint')}</p>
        <Field label={t('importAutoConnection')}><select data-auto-connection value={importPreferences.connection_id??''} disabled={busy} onChange={event=>void changePreferences({connection_id:event.target.value||null})}>
          <option value="">{t('importAutoDefault')}</option>
          {[...data.server,...(allowPersonal?data.personal:[])].filter(item=>!item.needs||item.id===importPreferences.connection_id).map(item=><option key={item.id} value={item.id}>{item.config.name}{item.needs?` (${t(`importAiNeeds_${item.needs}`)})`:''}</option>)}
        </select></Field>
        <label className="import-ai-check"><input type="checkbox" data-auto-ocr checked={importPreferences.ocr_enabled} disabled={busy} onChange={event=>void changePreferences({ocr_enabled:event.target.checked})}/>{t('importAutoOcr')}</label>
        <p className="project-hint">{t('importAutoOcrHint')}</p>
      </section>}
      {server&&data.can_manage_server&&<><label className="import-ai-check"><input type="checkbox" data-allow-personal-ai checked={allowPersonal} disabled={busy}
        aria-describedby="personal-ai-policy-hint" onChange={event=>void personalPolicy(event.target.checked)}/>{t('serverAiPersonalAllowed')}</label>
        <p id="personal-ai-policy-hint" className="project-hint">{t('serverAiPersonalHint')}</p></>}
      {!server&&!allowPersonal&&<p className="project-note" data-personal-ai-disabled>{t('importAiNeeds_personal_not_allowed')}</p>}
      {!server&&<section><h4>{t('importAiBudget')}</h4><p>{data.limits.currency} · {t('importAiField_monthly_limit')}: {data.limits.monthly_limit} · {t('importAiField_job_limit')}: {data.limits.job_limit}</p>
        <button type="button" className="project-button" onClick={()=>setBudget(true)}>{t('importAiEditBudget')}</button></section>}
      {!server&&<section><h4>{t('importAiMine')}</h4>{data.personal.length?data.personal.map(item=>card(item,true)):<p>{t('importAiEmpty')}</p>}
        <button type="button" className="project-button" disabled={!allowPersonal} onClick={()=>setEdit({scope:'personal'})}><Plus size={18}/>{t('importAiAdd')}</button></section>}
      <section><h4>{t('importAiServer')}</h4><p>{t('importAiServerHint')}</p>{data.server.length?data.server.map(item=>card(item,server&&data.can_manage_server)):<p>{t('importAiServerEmpty')}</p>}
        {server&&data.can_manage_server&&<button type="button" className="project-button" onClick={()=>setEdit({scope:'server'})}><Plus size={18}/>{t('importAiAddServer')}</button>}</section>
      {server&&data.can_manage_server&&<section><h4>{t('importAiLocalServers')}</h4><p>{t('importAiLocalServersHint')}</p>
        {data.local_policy.origins.map(origin=><p className="import-ai-address" key={origin}>{origin}</p>)}
        <button type="button" className="project-button" onClick={()=>setPolicy(true)}>{t('edit')}</button></section>}
      <button type="button" className="project-button" onClick={()=>void(async()=>{try{const value=await api.exported();if(!isCurrent(visit))return;const url=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}));
        const link=document.createElement('a');link.href=url;link.download='import-ai-settings.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(problem){if(isCurrent(visit))setError(errorText(t,problem));}})()}><Download size={18}/>{t('importAiExport')}</button>
      {usage&&<UsagePanel administrator={server&&data.can_manage_server}/>}
      {edit&&<ConnectionForm {...edit} allowLocal={data.can_manage_server} onClose={()=>setEdit(null)} onSaved={load}/>}
      {budget&&<BudgetForm value={data.limits} onClose={()=>setBudget(false)} onSaved={load}/>}
      {policy&&<PolicyForm value={data.local_policy} onClose={()=>setPolicy(false)} onSaved={load}/>}
      {removal&&<FormDialog t={t} title={t('importAiRemove')} action={t('remove')} busy={busy} error={error} onClose={()=>setRemoval(null)} onSubmit={()=>void(async()=>{
        setBusy(true);setError('');try{await api.remove(removal,removeOp.current);if(isCurrent(visit)){await load();setRemoval(null);}}catch(problem){if(isCurrent(visit))setError(errorText(t,problem));}finally{setBusy(false);}
      })()}><p>{t('importAiRemoveHint')}</p><p>{removal.config.name}</p></FormDialog>}
    </>}
  </div>;
}
