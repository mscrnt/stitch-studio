/** The client for private source-text extraction (stitch-source/1). Every request goes through the Visit-bound client, so an
 *  answer for another person or another visit is never shown. Nothing here is kept offline. */
import { fetchFile, request } from '../projects/api.ts';
import type { Diagnostic, SourcePage } from './sourceText.ts';

export * from './sourceText.ts';

export type ExtractionStatus = 'queued' | 'running' | 'complete' | 'partial' | 'needs_ocr' | 'failed' | 'cancelled' | 'interrupted';
export const OPEN: ExtractionStatus[] = ['queued', 'running'];
export const FINISHED: ExtractionStatus[] = ['complete', 'partial', 'needs_ocr'];
export const extractionOcrLanguage = (version = '') => /^(?:1\.2|1\.4|1\.6)-([a-z]{2})$/.exec(version)?.[1] ?? '';

export interface SourceFile {
  asset_id: string; role: 'pdf' | 'source' | 'text' | 'reading'; position: number; filename: string; media_type: string; sha256: string; size: number;
  kind: 'pdf' | 'text'; present: boolean;
}
export interface SourceRevision { id: string; number: number; origin: string; captured_at: string; files: SourceFile[] }
export interface Sources { current_revision_id: string | null; revisions: SourceRevision[]; ocr_languages?: string[] }

export interface Extraction {
  id: string; recipe_id: string; revision_id: string; revision_number: number; asset_id: string; filename: string; role: string;
  media_type: string; source_sha256: string; source_size: number; kind: 'pdf' | 'text'; status: ExtractionStatus; failure_code: string | null;
  page_count: number | null; word_count: number | null; uncertain_pages: number | null; needs_ocr_pages: number | null;
  created_at: string; started_at: string | null; finished_at: string | null; expires_at: string | null; cancel_requested: boolean;
  progress: { done: number; total: number }; has_result: boolean; extractor_version?: string;
}

export interface PageSlice { extraction: Extraction; total: number; first: number; pages: SourcePage[]; status: string; diagnostics: Diagnostic[] }

const at = (id: string) => encodeURIComponent(id);

export const loadSources = (recipe: string) => request<Sources>('GET', `/recipes/${at(recipe)}/extraction-sources`, undefined, 60_000);
export const listExtractions = (recipe: string) => request<{ items: Extraction[]; days: number }>('GET', `/recipes/${at(recipe)}/extractions`);
export const startExtraction = (recipe: string, body: { operation_id: string; revision_id: string; asset_id: string; profile?: 'community-layout/1' | 'community-layout/2' | 'community-layout/3' | `community-ocr/${1 | 2 | 3}/${string}` }) =>
  request<Extraction>('POST', `/recipes/${at(recipe)}/extractions`, body);
/** Saves the pattern as it is now as a version, or finds the identical one. */
export const saveVersion = (recipe: string) => request<unknown>('POST', `/recipes/${at(recipe)}/revisions`, undefined, 120_000);
export const loadExtraction = (id: string) => request<Extraction>('GET', `/extractions/${at(id)}`);
export const cancelExtraction = (id: string, operation_id: string) => request<Extraction>('POST', `/extractions/${at(id)}/cancel`, { operation_id });
export const deleteExtraction = (id: string, operation_id: string) => request<{ deleted: boolean }>('POST', `/extractions/${at(id)}/delete`, { operation_id });
export const PAGES_AT_ONCE = 5;
export const loadPages = (id: string, first: number) =>
  request<PageSlice>('GET', `/extractions/${at(id)}/pages?first=${first}&count=${PAGES_AT_ONCE}`, undefined, 60_000);
export const pagePicture = (id: string, page: number) => fetchFile(`/extractions/${at(id)}/pages/${page}/picture`);

/** Hands a download to the browser: the plain text in the person's language and chosen order, or the manifest. */
export async function saveExtraction(id: string, what: 'text' | 'manifest', language = 'en', order: 'proposed' | 'original' = 'proposed') {
  const path = what === 'text' ? `/extractions/${at(id)}/text?${new URLSearchParams({ language, order })}` : `/extractions/${at(id)}/manifest`;
  const { data, name } = await fetchFile(path);
  const link = document.createElement('a');
  link.href = URL.createObjectURL(data);
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}
