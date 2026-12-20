/** Written-pattern drafts (stitch-native/1): the client. Every request goes through the Visit-bound client, so an answer for
 *  another person or another visit is never shown. Nothing here is kept offline. */
import { ApiError, fetchFile, request } from '../projects/api.ts';
import type { Translate } from '../projects/text.ts';
import type { Craft, Draft, DraftVersion, NativeDocument, Review, Terms } from './nativeReview.ts';

export * from './nativeReview.ts';

export interface DocumentAnswer { draft: Draft; version: number; document_sha256: string; document: NativeDocument }
export interface Approved { draft: Draft | null; revision: { id: string; number: number; source_number: number } }

const at = (id: string) => encodeURIComponent(id);

export const listDrafts = (recipe: string, before = '') =>
  request<{ items: Draft[]; days: number; next: string | null }>('GET', `/recipes/${at(recipe)}/native-drafts${before ? `?${new URLSearchParams({ before })}` : ''}`);
export const startDraft = (recipe: string, body: { operation_id: string; extraction_id: string; craft: Craft; language: string; terminology: Terms; profile?: 'community-en/1' | 'community-en/2' | 'community-en/3' | 'community-en/4' | 'community-en/5' | 'community-en/6' | 'community-en/7' | 'community-en/8' | 'community-en/9' | 'community-en/10' | 'community-en/11' | 'community-en/12' }) =>
  request<Draft>('POST', `/recipes/${at(recipe)}/native-drafts`, body);
export const loadDraft = (id: string) => request<Draft>('GET', `/native-drafts/${at(id)}`);
export const draftVersions = (id: string) => request<{ items: DraftVersion[] }>('GET', `/native-drafts/${at(id)}/versions`);
export const readDraft = (id: string, version = 0) =>
  request<DocumentAnswer>('GET', `/native-drafts/${at(id)}/document${version ? `?version=${version}` : ''}`, undefined, 60_000);
export const saveDraft = (id: string, body: { operation_id: string; base_version: number; base_sha256: string; review: Review }) =>
  request<Draft>('POST', `/native-drafts/${at(id)}/save`, body, 150_000);
export const approveDraft = (id: string, body: {
  operation_id: string; version: number; document_sha256: string; source_revision_id: string; manifest_sha256: string; source_reviewed: true;
}) => request<Approved>('POST', `/native-drafts/${at(id)}/approve`, body, 120_000);
export const cancelDraft = (id: string, operation_id: string) => request<Draft>('POST', `/native-drafts/${at(id)}/cancel`, { operation_id });
export const deleteDraft = (id: string, operation_id: string) => request<{ deleted: boolean }>('POST', `/native-drafts/${at(id)}/delete`, { operation_id });
export const draftPicture = (id: string, page: number) => fetchFile(`/native-drafts/${at(id)}/pages/${page}/picture`);
export const figurePicture = (id:string,page:number) => fetchFile(`/native-drafts/${at(id)}/figures/pages/${page}/picture`);

export interface SourceReading {
  id:string;page:number;original:string;current:string;text:string;evidence:string[];
  correction:import('./nativeReview.ts').Correction;
  unchecked?:boolean;classifications?:import('./nativeReview.ts').Classification[];
}
export interface SourceReadings {
  schema:'stitch-source-readings/1';version:number;document_sha256:string;
  images:import('../ai-import/api.ts').SourceImage[];passages:{first:number;last:number;total:number};
  source_units:number;readings:SourceReading[];edited_kept:number;
}
export const sourceReadings=(base:DocumentAnswer,choices:{image_views:import('./SourceAreaPicker.tsx').SourceArea[];pages:number[]})=>
  request<SourceReadings>('POST',`/native-drafts/${at(base.draft.id)}/source-readings`,{
    base_version:base.version,base_sha256:base.document_sha256,include_work:true,...choices},150_000);

async function hand(path: string) {
  const { data, name } = await fetchFile(path);
  const link = document.createElement('a');
  link.href = URL.createObjectURL(data);
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}
/** The draft's JSON, as saved at one version: not approved, and labelled so. */
export const downloadDraft = (id: string, version: number) => hand(`/native-drafts/${at(id)}/download?version=${version}`);
/** The approved written pattern of a version of the pattern. */
export const downloadApproved = (recipe: string, revision: string) => hand(`/recipes/${at(recipe)}/revisions/${at(revision)}/native`);

const PASSING = new Set(['native_not_found', 'native_changed', 'native_source_changed', 'native_source_not_passed', 'native_unavailable', 'native_too_large',
  'check_timeout', 'check_memory_limit']);
/** Words for what went wrong with a written pattern that was to be passed on, or null when it was something else. */
export function nativeProblem(error: unknown, t: Translate): string | null {
  if (error instanceof ApiError && error.code.startsWith('chart_')) {
    return t(['chart_source_not_passed', 'chart_unavailable'].includes(error.code) ? 'chartPassMissing' : 'chartPassChanged');
  }
  return error instanceof ApiError && PASSING.has(error.code) ? t(`passError_${error.code}`) : null;
}
