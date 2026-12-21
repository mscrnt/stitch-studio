/** The client for imports, pattern text, history and exports. */
import { ApiError, discardWork, fetchFile, isUnreachable, request, send } from '../projects/api.ts';
import { currentVisit, isCurrent } from '../offline/visit.ts';
import { removeKept } from '../offline/keep.ts';
import type { Translate } from '../projects/text.ts';
import type { TextFormat, TextOrigin } from '../projects/types.ts';

export const DETAIL_KEYS = ['designer', 'source_name', 'source_url', 'difficulty', 'terminology', 'hook_sizes', 'gauge', 'dimensions', 'materials'] as const;
export type DetailKey = typeof DETAIL_KEYS[number];
/** Empty means that nobody has said it. */
export type Details = Record<DetailKey, string>;

export type TextState = TextOrigin | 'none' | 'pending' | 'failed';
export interface PatternText { content: string; format: TextFormat; origin: TextOrigin; language: string; unreadable: number }
export interface Original {
  id: string; position: number; kind: 'pdf' | 'image' | 'text' | 'markdown' | 'page'; filename: string; media_type: string; sha256: string; size: number;
  origin: 'upload' | 'paste' | 'website' | 'found' | 'community'; source_url: string; added_at: string;
}
interface Pattern { id: string; title: string; file_type: 'pdf' | 'images' | 'text'; images: string[]; thumbnail_path?: string }

/** An import that waits for its person to look through it. */
export interface Waiting {
  recipe_id: string; group_name: string; recipe: Pattern; pdf_pages: string[]; text: PatternText | null; text_state: TextState;
  proposed: Details; missing_fonts: string[]; originals: Original[]; page?: { pictures: number; crochet: boolean; sections?: WebSection[] } | null;
}
export interface WebSection { id: string; title: string; level: number; start: number; end: number }
export const NO_PAGE = ['blocked', 'login', 'no_text', 'missing', 'unsupported', 'too_large', 'unavailable'] as const;
export type LinkAnswer = ({ outcome: 'staged' } & Waiting) | { outcome: typeof NO_PAGE[number] };

const at = (id: string) => encodeURIComponent(id);

export const uploadGroup = (name: string, files: File[]) => {
  const body = new FormData();
  body.append('group_name', name);
  files.forEach(file => body.append('files', file, file.name));
  return send<Waiting>('/import/upload-group', body, 600_000);
};
export const pasteText = (data: { text: string; title: string; format: 'plain' | 'markdown' }) => request<Waiting>('POST', '/import/text', data, 60_000);
export const readLink = (url: string) => request<LinkAnswer>('POST', '/import/link', { url }, 90_000);
export const waitingImports = () => request<{ items: Waiting[] }>('GET', '/import/queue', undefined, 60_000).then(answer => answer.items);
export const confirmImport = (id: string, data: {
  title: string; description: string; categories: string; tags: string; details: Details; text?: string;
}) => request<{ recipe_id: string }>('POST', `/import/confirm/${at(id)}`, { ...data, native_import: true }, 120_000);
export const discardImport = (id: string) => request<unknown>('POST', `/import/discard/${at(id)}`);

export interface Known { id: string; title: string }
export interface Duplicates { content_duplicates: Known[]; title_duplicates: Known[]; source_duplicates: Known[] }
export const findDuplicates = (id: string, title: string) =>
  request<Duplicates>('GET', `/import/check-duplicate/${at(id)}?${new URLSearchParams({ title })}`);

/** `base_updated_at` names the text that was edited, so that one window cannot undo the work of another unseen. */
export const saveText = (id: string, data: { content_markdown: string; language: string; format_version: TextFormat; base_updated_at: string }) =>
  request<Record<string, unknown>>('PUT', `/recipes/${at(id)}/text-version`, data, 60_000);

/** Adds labels to several patterns: to all of them or, if one is refused, to none. Then `detail.recipe_ids` of the error names those. */
export const labelPatterns = (ids: string[], labels: { tags: string[]; categories: string[] }) =>
  request<{ updated: number }>('PUT', '/recipes/bulk-update', { ids, ...labels }, 60_000);

export const savePattern = (id: string, body: FormData) => send<Record<string, unknown>>(`/recipes/${at(id)}`, body, 60_000, 'PUT');
/** How many of the person's projects use a pattern. */
export interface ProjectUse { own: number; project_ids: string[] }
export const projectUse = (id: string) => request<ProjectUse>('GET', `/recipes/${at(id)}/project-use`);
export async function deletePattern(id: string, projectIds?: string[], keepProjects = false): Promise<unknown> {
  const visit = currentVisit();
  const result = await request<unknown>('DELETE', `/recipes/${at(id)}`, keepProjects ? { keep_projects: true } : projectIds === undefined ? undefined : { project_ids: projectIds }, 60_000);
  for (const project of projectIds ?? []) {
    if (!visit.user || !isCurrent(visit)) break;
    await discardWork(visit.user, project).catch(() => undefined);
    if (isCurrent(visit)) await removeKept(project).catch(() => undefined);
  }
  return result;
}
export const setFavorite = (id: string, favorite: boolean) =>
  request<{ favorite: boolean }>(favorite ? 'PUT' : 'DELETE', `/recipes/${at(id)}/favorite`);
export const listOriginals = (id: string) => request<{ originals: Original[] }>('GET', `/recipes/${at(id)}/originals`).then(answer => answer.originals);
export const revisionText = (id: string, revision: string) =>
  request<{ text: PatternText | null }>('GET', `/recipes/${at(id)}/revisions/${at(revision)}/text`, undefined, 60_000).then(answer => answer.text);

// ── Exports ──────────────────────────────────────────────────────────────────

export type Format = 'original' | 'pdf' | 'textpdf' | 'text' | 'markdown' | 'zip' | 'json';
export interface Subject { recipe?: string; revision?: string; project?: string }

/** Asks the server for the file and hands it to the browser to save. */
export async function saveExport({ recipe, revision, project }: Subject, format: Format): Promise<void> {
  const query = new URLSearchParams({ format, ...(revision ? { revision_id: revision } : {}) });
  const { data, name } = await fetchFile(`${project ? `/projects/${at(project)}` : `/recipes/${at(recipe!)}`}/export?${query}`);
  const link = document.createElement('a');
  link.href = URL.createObjectURL(data);
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}

const EXPLAINED = new Set([
  'unsupported_file', 'file_too_large', 'unreadable_file', 'unreadable_text', 'one_pattern', 'too_many_files', 'import_not_found', 'invalid_details', 'invalid_url',
  'not_allowed', 'too_many', 'text_unavailable', 'pdf_letters', 'pdf_pictures', 'pdf_too_long', 'asset_missing', 'asset_changed', 'no_originals', 'stale', 'text_too_large', 'text_empty',
]);

/** What went wrong, in words for the person. */
export function explain(error: unknown, t: Translate): string {
  if (isUnreachable(error)) return t('stockNeedsConnection');
  return t(error instanceof ApiError && EXPLAINED.has(error.code) ? `libraryError_${error.code}` : 'projectActionFailed');
}

export const fileSize = (bytes: number) => bytes < 1_000_000 ? `${Math.max(1, Math.round(bytes / 1000))} kB` : `${(bytes / 1_000_000).toFixed(1)} MB`;
