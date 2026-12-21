/** Configuration only. Provider requests use the consented import flow. */
import { fetchFile, request } from '../projects/api.ts';

export interface Config {
  name: string; provider: 'openai'|'anthropic'|'openai_compatible'|'ollama'; base_url: string; model: string;
  billing: 'hosted'|'local'; currency: string; input_rate: string|null; output_rate: string|null;
  rate_date: string|null; output_limit: number; monthly_limit?: string; member_limit?: string; job_limit?: string;
  response_mode?: 'prompt'|'json_schema'|'native_tools';
  thinking?: 'default'|'on'|'off';
}
export interface Connection { id: string; scope: 'personal'|'server'; version: number; enabled: boolean; config: Config; key_set: boolean; needs: string|null; tested: boolean }
export interface Limits { currency: string; monthly_limit: string; job_limit: string; version: number }
export interface Policy { origins: string[]; version: number; allow_personal?:boolean }
export interface ImportPreferences { enabled:boolean; ocr_enabled:boolean; connection_id:string|null; version:number }
export interface Settings { personal: Connection[]; server: Connection[]; limits: Limits; local_policy: Policy; preferences:ImportPreferences; can_manage_server: boolean; default:{connection_id:string|null;version:number} }
export const savePreferences=(value:ImportPreferences)=>request<ImportPreferences>('PUT','/import-ai/preferences',value);
export const read = () => request<Settings>('GET','/import-ai/settings');
export const create = (operation_id: string, scope: Connection['scope'], config: Config & { enabled: boolean }, secret: { api_key?: string|null }) =>
  request<Connection>('POST','/import-ai/connections',{operation_id,scope,config,...secret});
export const change = (id: string, operation_id: string, version: number, config: Config & { enabled: boolean }, secret: { api_key?: string|null }) =>
  request<Connection>('PUT',`/import-ai/connections/${encodeURIComponent(id)}`,{operation_id,version,config,...secret});
export const remove = (item: Connection, operation_id: string) =>
  request<{removed:boolean}>('POST',`/import-ai/connections/${encodeURIComponent(item.id)}/remove`,{operation_id,version:item.version});
export const limits = (value: Limits, operation_id: string) => request<Limits>('PUT','/import-ai/limits',{...value,operation_id});
export const policy = (value: Policy, operation_id: string) => request<Policy>('PUT','/import-ai/local-policy',{...value,operation_id});
export const exported = () => request<unknown>('GET','/import-ai/export');
export const setDefault=(connection_id:string|null,version:number,operation_id:string)=>request('PUT','/import-ai/default',{connection_id,version,operation_id});

export interface Attempt {
  id:string;job_id?:string;source_title?:string|null;scope:'personal'|'server';billing:'hosted'|'local';currency:string;period:string;provider:Config['provider'];model:string;
  state:string;cost_state:string;quoted_cost:string;estimated_cost:string|null;recorded_cost:string|null;exposure:string;
  input_rate:string|null;output_rate:string|null;rate_date:string|null;created_at:string;started_at:string|null;finished_at:string|null;expected:string;
  usage:{input_tokens:number|null;output_tokens:number|null;unpriced_units:Record<string,number>}|null;failure_code?:string|null;result_available?:boolean;
}
export interface UsageGroup {currency:string;billing:'hosted'|'local';provider:Config['provider'];model:string;attempts:number;estimated:string;recorded:string;held:string;unknown_exposure:string;unknown_count:number}
export interface UsageReport {period:string;groups:UsageGroup[];groups_limited:boolean;attempts:Attempt[];next:string|null}
export interface FundedReport {period:string;groups:UsageGroup[];groups_limited:boolean;unresolved:Attempt[];next:string|null}
export const usage=(period:string,cursor?:string)=>request<UsageReport>('GET','/import-ai/usage?'+new URLSearchParams({period,...(cursor?{cursor}:{})}));
export const fundedUsage=(period:string,cursor?:string)=>request<FundedReport>('GET','/admin/import-ai/usage?'+new URLSearchParams({period,...(cursor?{cursor}:{})}));
export const usageExport=(period:string)=>request<unknown>('GET','/import-ai/usage/export?'+new URLSearchParams({period}));
export const recordCost=(item:Attempt,amount:string,operation_id:string)=>request<Attempt>('POST',`/import-ai/usage/${encodeURIComponent(item.id)}/reconcile`,{operation_id,expected:item.expected,amount,confirm:true});

export interface Passages {first:number;last:number;total:number}
export interface ImageView {page:number;crop:[number,number,number,number]}
export interface ImageText {schema:'stitch-image-text/1';status:'text'|'no_text'|'unaligned'|'unavailable';frame:{width:number;height:number;rotate:number};
  lines:{id:string;text:string;box:[number,number,number,number];partial:boolean;sha256:string}[];truncated:boolean}
export interface SourceImage extends ImageView {source_sha256:string;image:{sha256:string;size:number;width:number;height:number;base64:string};context?:ImageText}
export interface ConsentPreview {
  id:string;consent_sha256:string;expires_at:string;funding:'personal'|'server';quoted_cost:string|null;stale:boolean;execution_ready:boolean;attempt:Attempt|null;
  source:{recipe_id:string;extraction_id:string;revision:number;filename:string;pages:number[];total_pages:number;needs_ocr_pages:number;passages:Passages;omitted_page_furniture:number};
  destination:Pick<Config,'provider'|'base_url'|'model'|'billing'|'currency'|'rate_date'|'output_limit'|'response_mode'|'thinking'>;
  rates:{input:string|null;output:string|null};
  payload:{system:string;images?:SourceImage[];input:{schema:string;library?:{schema:string};settings:{craft:string;language:string;terminology:string};scope:{pages:number[];text_only:boolean;other_pages:number};regions:{page:number;id:string;text:string;sha256:string}[]}};
}
export const preview=(recipe:string,extraction_id:string,connection_id:string,choices:{craft:string;language:string;terminology:string;pages:number[]|null;first_passage?:number;passage_count?:number;include_page_furniture?:boolean;draft_id?:string|null;image_views?:ImageView[]},operation_id:string)=>
  request<ConsentPreview>('POST',`/recipes/${encodeURIComponent(recipe)}/import-ai/preview`,{operation_id,extraction_id,connection_id,...choices},120_000);
export const sourceImage=(extraction:string,page:number)=>fetchFile(`/import-ai/sources/${encodeURIComponent(extraction)}/pages/${page}`);
export const confirm=(value:ConsentPreview,operation_id:string)=>request<Attempt>('POST',`/import-ai/consents/${encodeURIComponent(value.id)}/confirm`,{operation_id,consent_sha256:value.consent_sha256,confirm:true});
export const removePreview=(id:string)=>request('DELETE',`/import-ai/consents/${encodeURIComponent(id)}`);

export interface Suggestion {target:string;target_sha256:string;action:'rewrite'|'rewrite_work'|'keep'|'keep_prose'|'keep_work'|'keep_reference'|'keep_heading';text:string;original:string;page:number;explanation:string;uncertainty:string|null;origin?:'source_legend'|'model';context?:string;placement?:'details'|'manual'|'interpreted'|'reference'|'heading'}
export interface AttemptResult {attempt:Attempt;result:{draft:import('../library/native.ts').Draft;recipe:{id:string;title:string};source_units:number;passages:Passages;entries:Suggestion[]}|null}
export const attemptResult=(id:string)=>request<AttemptResult>('GET',`/import-ai/attempts/${encodeURIComponent(id)}`);
export const cancelAttempt=(id:string)=>request<Attempt>('POST',`/import-ai/attempts/${encodeURIComponent(id)}/cancel`);
export const applySuggestions=(id:string,base:import('../library/native.ts').DocumentAnswer,selected:string[],operation_id:string)=>
  request<{draft:import('../library/native.ts').Draft}>('POST',`/import-ai/attempts/${encodeURIComponent(id)}/apply`,{operation_id,draft_id:base.draft.id,base_version:base.version,base_sha256:base.document_sha256,selected,confirm:true},150000);
