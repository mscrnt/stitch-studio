/** Configuration only. Provider requests use the consented import flow. */
import { request } from '../projects/api.ts';

export interface Config {
  name: string; provider: 'openai'|'anthropic'|'openai_compatible'|'ollama'; base_url: string; model: string;
  billing: 'hosted'|'local'; currency: string; input_rate: string|null; output_rate: string|null;
  rate_date: string|null; output_limit: number; monthly_limit?: string; member_limit?: string; job_limit?: string;
}
export interface Connection { id: string; scope: 'personal'|'server'; version: number; enabled: boolean; config: Config; key_set: boolean; needs: string|null; tested: boolean }
export interface Limits { currency: string; monthly_limit: string; job_limit: string; version: number }
export interface Policy { origins: string[]; version: number }
export interface Settings { personal: Connection[]; server: Connection[]; limits: Limits; local_policy: Policy; can_manage_server: boolean }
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
