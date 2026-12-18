/** Charts (stitch-chart/1): the client. Every request goes through the Visit-bound client, so an answer for another person
 *  or another visit is never shown. Nothing here is kept offline. */
import { fetchFile, fetchPicture, request } from '../projects/api.ts';
import type { ChartDocument, ChartDraft, ChartReview, ChartSummary, ChartVersion, Selection } from './chartModel.ts';

export * from './chartModel.ts';

export interface ChartSource { id: string; role: string; position: number; filename: string; media_type: string; sha256: string; size: number }
export interface PageAbout { pages: number | null; page: number | null; frame: { width: number; height: number; unit: 'pt' | 'px' }; [key: string]: unknown }
export interface ChartAnswer { draft: ChartDraft; version: number; document_sha256: string; document: ChartDocument }
export interface ChartApproved { draft: ChartDraft | null; revision: { id: string; number: number; source_number?: number } }

const at = (id: string) => encodeURIComponent(id);
const version = (recipe: string, revision: string) => `/recipes/${at(recipe)}/revisions/${at(revision)}`;

export const chartSources = (recipe: string, revision: string) =>
  request<{ items: ChartSource[]; charts: number; most_charts: number }>('GET', `${version(recipe, revision)}/chart-sources`);
/** One page of a file, drawn from its exact bytes, with its size in the units a region is given in. */
export async function sourcePage(recipe: string, revision: string, asset: string, page: number) {
  const { data, about } = await fetchPicture(`${version(recipe, revision)}/chart-sources/${at(asset)}/page?page=${page}`, 'x-chart-about');
  return { data, about: JSON.parse(about ?? 'null') as PageAbout };
}
export async function draftPage(id: string, page: number) {
  const { data, about } = await fetchPicture(`/chart-drafts/${at(id)}/page?page=${page}`, 'x-chart-about');
  return { data, about: JSON.parse(about ?? 'null') as PageAbout };
}

export const listCharts = (recipe: string, before = '') =>
  request<{ items: ChartDraft[]; days: number; next: string | null }>('GET', `/recipes/${at(recipe)}/chart-drafts${before ? `?${new URLSearchParams({ before })}` : ''}`);
export const startChart = (recipe: string, body: { operation_id: string; revision_id: string; asset_id: string; selection: Selection }) =>
  request<ChartDraft>('POST', `/recipes/${at(recipe)}/chart-drafts`, body);
export const loadChart = (id: string) => request<ChartDraft>('GET', `/chart-drafts/${at(id)}`);
export const chartVersions = (id: string) => request<{ items: ChartVersion[] }>('GET', `/chart-drafts/${at(id)}/versions`);
export const readChart = (id: string, at_version = 0) =>
  request<ChartAnswer>('GET', `/chart-drafts/${at(id)}/document${at_version ? `?version=${at_version}` : ''}`, undefined, 60_000);
export const chartPreview = (id: string, at_version = 0) => fetchFile(`/chart-drafts/${at(id)}/preview${at_version ? `?version=${at_version}` : ''}`);
export const saveChart = (id: string, body: { operation_id: string; base_version: number; base_sha256: string; review: ChartReview }) =>
  request<ChartDraft>('POST', `/chart-drafts/${at(id)}/save`, body, 120_000);
export const reselectChart = (id: string, body: { operation_id: string; base_version: number; base_sha256: string | null; selection: Selection }) =>
  request<ChartDraft>('POST', `/chart-drafts/${at(id)}/reselect`, body);
export const approveChart = (id: string, body: {
  operation_id: string; version: number; document_sha256: string; source_revision_id: string; file_sha256: string; source_reviewed: true;
}) => request<ChartApproved>('POST', `/chart-drafts/${at(id)}/approve`, body, 120_000);
export const cancelChart = (id: string, operation_id: string) => request<ChartDraft>('POST', `/chart-drafts/${at(id)}/cancel`, { operation_id });
export const deleteChart = (id: string, operation_id: string) => request<{ deleted: boolean }>('POST', `/chart-drafts/${at(id)}/delete`, { operation_id });

export const revisionCharts = (recipe: string, revision: string) => request<{ items: ChartSummary[] }>('GET', `${version(recipe, revision)}/charts`);
export const readApprovedChart = (recipe: string, revision: string, position: number) =>
  request<{ chart: ChartSummary; revision_number: number; document: ChartDocument }>('GET', `${version(recipe, revision)}/charts/${position}`, undefined, 60_000);
export const approvedPreview = (recipe: string, revision: string, position: number) => fetchFile(`${version(recipe, revision)}/charts/${position}/preview`);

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
/** The draft's JSON at one version: not approved, and labelled so. */
export const downloadChartDraft = (id: string, at_version: number) => hand(`/chart-drafts/${at(id)}/download?version=${at_version}`);
/** An approved chart of a version of the pattern, exactly as it was approved. */
export const downloadApprovedChart = (recipe: string, revision: string, position: number) => hand(`${version(recipe, revision)}/charts/${position}/download`);
