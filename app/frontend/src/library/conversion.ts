import { ApiError, newId, request } from '../projects/api.ts';
import type { Craft, Terms } from './native.ts';

export interface ImportSettings { craft: Craft | 'auto'; language: 'en' | 'other'; terminology: Terms }
export interface Conversion {
  id: string; recipe_id: string; revision_id: string; extraction_id: string | null; draft_id: string | null; approved_revision_id: string | null;
  state: 'queued' | 'extracting' | 'choices' | 'reading' | 'review' | 'approved' | 'needs_source' | 'failed' | 'interrupted' | 'cancelled';
  failure_code: string | null; version: number; created_at: string; settings: ImportSettings;
  assistance?:{state:'waiting'|'preparing'|'sending'|'review'|'skipped'|'failed'|'cancelled';attempt_id:string|null;first_passage:number;total:number|null;batches:number;failure_code:string|null}|null;
}
const at = (recipe: string) => `/recipes/${encodeURIComponent(recipe)}/native-import`;
export const getConversion = (recipe: string) => request<{ run: Conversion | null }>('GET', at(recipe));
export const stopImportHelp=(recipe:string,run:Conversion)=>request<{run:Conversion}>('POST',at(recipe)+'/assistance/cancel',{run:run.id});
export const startConversion = (recipe: string, operation_id: string, settings?: ImportSettings) =>
  request<{ run: Conversion }>('POST', at(recipe) + '/start', { operation_id, ...(settings ? { settings } : {}) });
export async function resumeAuthored(recipe:string,receipt:string,operation_id:string):Promise<{run:Conversion}>{
  try{return await request('POST',`/pattern-authoring/${encodeURIComponent(receipt)}/retry`,{operation_id});}
  catch(reason){
    // Later edits belong to the ordinary, explicit organisation flow. They are
    // never approved by the receipt for the author's earlier words.
    if(reason instanceof ApiError&&reason.code==='author_source_changed')return startConversion(recipe,operation_id);
    throw reason;
  }
}
export const chooseConversion = (recipe: string, operation_id: string, run: Conversion, settings: ImportSettings) =>
  request<{ run: Conversion }>('POST', at(recipe) + '/choices', { operation_id, run: run.id, version: run.version, settings });
export const stopConversion = (recipe: string, operation_id: string, run: Conversion) =>
  request<{ run: Conversion }>('POST', at(recipe) + '/cancel', { operation_id, run: run.id });
export const finishConversion = async (recipe: string, run: Conversion, revision_id: string) => {
  const latest = (await getConversion(recipe)).run;
  if (!latest || latest.id !== run.id) throw new Error('conversion_changed');
  return request<{ run: Conversion }>('POST', at(recipe) + '/finish', { operation_id: newId(), run: run.id, version: latest.version, revision_id });
};
