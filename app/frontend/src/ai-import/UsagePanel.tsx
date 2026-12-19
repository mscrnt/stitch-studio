import { useCallback,useEffect,useRef,useState } from 'react';
import { Download } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { isCurrent } from '../offline/visit.ts';
import { newId } from '../projects/api.ts';
import { Field,FormDialog,plain } from '../stash/parts.tsx';
import { errorText } from './errors.ts';
import * as api from './api.ts';
import SuggestionDialog from './SuggestionDialog.tsx';

export const money=(currency:string,value:string)=>`${currency} ${value.replace(/\.?0+$/,'')||'0'}`;

function CostForm({item,onClose,onSaved}:{item:api.Attempt;onClose:()=>void;onSaved:()=>Promise<void>}){
  const {t,visit}=useApp();const [amount,setAmount]=useState(''),[checked,setChecked]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const operation=useRef(newId());
  return <FormDialog t={t} title={t('importAiRecordCost')} action={t('save')} busy={busy} error={error} dirty={Boolean(amount)||checked} disabled={!amount.trim()||!checked}
    onClose={onClose} onSubmit={()=>void(async()=>{setBusy(true);setError('');try{await api.recordCost(item,plain(amount),operation.current);if(isCurrent(visit)){await onSaved();onClose();}}
      catch(problem){if(isCurrent(visit))setError(errorText(t,problem));}finally{setBusy(false);}})()}>
    <p>{t('importAiRecordHint')}</p><p>{item.model} · {new Date(item.created_at).toLocaleString()}</p>
    <Field label={`${t('importAiAmount')} (${item.currency})`}><input name="amount" inputMode="decimal" maxLength={20} value={amount} onChange={e=>{setAmount(e.target.value);operation.current=newId();}}/></Field>
    <label className="import-ai-check"><input name="cost-confirm" type="checkbox" checked={checked} onChange={e=>{setChecked(e.target.checked);operation.current=newId();}}/>{t('importAiCheckedCost')}</label>
  </FormDialog>;
}

export default function UsagePanel({administrator}:{administrator:boolean}){
  const {t,visit,language}=useApp();const [month,setMonth]=useState(()=>new Date().toISOString().slice(0,7));
  const [own,setOwn]=useState<api.UsageReport|null>(null),[funded,setFunded]=useState<api.FundedReport|null>(null),[record,setRecord]=useState<api.Attempt|null>(null);
  const [error,setError]=useState(''),[busy,setBusy]=useState(false);const sequence=useRef(0);
  const [suggestions,setSuggestions]=useState<string|null>(null);
  const load=useCallback(async(cursor?:string)=>{const ticket=++sequence.current;setBusy(true);try{
    const [mine,server]=await Promise.all([api.usage(month,cursor),administrator?api.fundedUsage(month):Promise.resolve(null)]);
    if(isCurrent(visit)&&ticket===sequence.current){setOwn(previous=>cursor&&previous?.period===mine.period?{...mine,attempts:[...previous.attempts,...mine.attempts]}:mine);setFunded(server);setError('');}
  }catch(problem){if(isCurrent(visit)&&ticket===sequence.current)setError(errorText(t,problem));}finally{if(ticket===sequence.current)setBusy(false);}},[visit,month,administrator,language]);
  useEffect(()=>{setRecord(null);setSuggestions(null);},[visit,month,administrator]);
  useEffect(()=>{setOwn(null);setFunded(null);void load();return()=>{sequence.current++;};},[load]);
  const olderFunded=async()=>{if(!funded?.next)return;const ticket=sequence.current;setBusy(true);try{const next=await api.fundedUsage(month,funded.next);
    if(isCurrent(visit)&&ticket===sequence.current)setFunded(previous=>previous?{...next,unresolved:[...previous.unresolved,...next.unresolved]}:next);
  }catch(problem){if(isCurrent(visit)&&ticket===sequence.current)setError(errorText(t,problem));}finally{if(ticket===sequence.current)setBusy(false);}};
  const groups=(items:api.UsageGroup[])=><div className="import-ai-grid">{items.map(g=><article className="import-ai-card" key={[g.currency,g.billing,g.provider,g.model].join(':')}>
    <h5>{g.model}</h5><p>{t(`importAiProvider_${g.provider}`)} · {t('importAiRequests')}: {g.attempts}</p>
    {g.billing==='local'?<p>{t('importAiLocalCost')}</p>:<>
      <p>{t('importAiEstimated')}: {money(g.currency,g.estimated)}</p><p>{t('importAiRecorded')}: {money(g.currency,g.recorded)}</p>
      <p>{t('importAiReserved')}: {money(g.currency,g.held)}</p>
      {g.unknown_count>0&&<p>{t('importAiUnknownCost')}: {g.unknown_count} · {t('importAiHeld')}: {money(g.currency,g.unknown_exposure)}</p>}
    </>}
  </article>)}</div>;
  const item=(value:api.Attempt,canRecord:boolean)=><article className="import-ai-card" key={value.id} data-ai-attempt={value.id}>
    <h5>{value.source_title||t('importAiEarlierImport')}</h5><p>{value.model} · {new Date(value.created_at).toLocaleString(language)}</p>
    <p>{t(`importAiAttempt_${value.state}`)} · {t(`importAiCost_${value.cost_state}`)}</p>
    {value.billing==='hosted'&&<p>{t('importAiCounted')}: {money(value.currency,value.exposure)}</p>}
    {value.usage&&<p>{t('importAiTokens')}: {value.usage.input_tokens??'—'} / {value.usage.output_tokens??'—'}</p>}
    {(value.result_available||['reserved','sending'].includes(value.state))&&value.job_id&&<button type="button" className="project-button" onClick={()=>setSuggestions(value.id)}>{t('importAiViewSuggestions')}</button>}
    {canRecord&&value.billing==='hosted'&&value.cost_state==='unknown'&&!['reserved','sending'].includes(value.state)&&<button type="button" className="project-button" onClick={()=>setRecord(value)}>{t('importAiRecordCost')}</button>}
  </article>;
  return <section data-ai-usage><h4>{t('importAiUsage')}</h4><p>{t('importAiUsageHint')}</p>
    <Field label={t('importAiMonth')}><input name="usage-month" type="month" value={month} onChange={e=>{if(e.target.value)setMonth(e.target.value);}}/></Field>
    {error&&<p role="alert">{error}</p>}
    {own?<><h5>{t('importAiOwnUsage')}</h5>{own.groups.length?groups(own.groups):<p>{t('importAiNoUsage')}</p>}
      {own.groups_limited&&<p>{t('importAiReportLimited')}</p>}
      {own.attempts.map(value=>item(value,value.scope==='personal'||administrator))}
      {own.next&&<button type="button" className="project-button" disabled={busy} onClick={()=>void load(own.next!)}>{t('importAiOlder')}</button>}
      <button type="button" className="project-button" onClick={()=>void(async()=>{try{const value=await api.usageExport(month);if(!isCurrent(visit))return;const url=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}));
        const link=document.createElement('a');link.href=url;link.download='import-ai-usage.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(problem){if(isCurrent(visit))setError(errorText(t,problem));}})()}><Download size={18}/>{t('importAiDownloadUsage')}</button>
    </>:<p>{t('loading')}</p>}
    {administrator&&funded&&<div data-ai-funded><h5>{t('importAiFundedUsage')}</h5><p>{t('importAiFundedHint')}</p>{funded.groups.length?groups(funded.groups):<p>{t('importAiNoUsage')}</p>}
      {funded.groups_limited&&<p>{t('importAiReportLimited')}</p>}{funded.unresolved.map(value=>item(value,true))}
      {funded.next&&<button type="button" className="project-button" disabled={busy} onClick={()=>void olderFunded()}>{t('importAiOlder')}</button>}</div>}
    {record&&<CostForm item={record} onClose={()=>setRecord(null)} onSaved={()=>load()}/>}
    {suggestions&&<SuggestionDialog attempt={suggestions} onClose={()=>{setSuggestions(null);void load();}}/>}
  </section>;
}
