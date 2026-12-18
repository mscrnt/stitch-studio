/** Written-pattern drafts (stitch-native/1): the client. Every request goes through the Visit-bound client, so an answer for
 *  another person or another visit is never shown. Nothing here is kept offline. */
import { fetchFile, request } from '../projects/api.ts';
import type { Craft, Draft, DraftVersion, NativeDocument, Review, Terms } from './nativeReview.ts';

export * from './nativeReview.ts';

export interface DocumentAnswer { draft: Draft; version: number; document_sha256: string; document: NativeDocument }
export interface Approved { draft: Draft | null; revision: { id: string; number: number; source_number: number } }

const at = (id: string) => encodeURIComponent(id);

export const listDrafts = (recipe: string, before = '') =>
  request<{ items: Draft[]; days: number; next: string | null }>('GET', `/recipes/${at(recipe)}/native-drafts${before ? `?${new URLSearchParams({ before })}` : ''}`);
export const startDraft = (recipe: string, body: { operation_id: string; extraction_id: string; craft: Craft; language: string; terminology: Terms }) =>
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
