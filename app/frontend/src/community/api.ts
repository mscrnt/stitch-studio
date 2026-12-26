/** The catalog of Community patterns: looking around, taking a copy, and looking after it. Online only. */
import { ApiError, isOver, isUnreachable, request } from '../projects/api.ts';
import { fill, type Translate } from '../projects/text.ts';
import type { TextFormat } from '../projects/types.ts';
import type { Details } from '../library/api.ts';
import type { LineageStep, SnapshotFile } from '../publishing/api.ts';
import type { PassedOn } from '../library/PassedOn.tsx';
import type { PassedChart } from '../library/PassedCharts.tsx';

export const CRAFTS = ['crochet', 'knitting', 'other'] as const;
export const LANGUAGES = ['en', 'no', 'de', 'fr', 'es', 'hu'] as const;

export interface Mine { recipe_id: string; version: number }
/** What a list shows of a version. */
export interface Facts {
  id: string; version: number; title: string; summary: string; craft: typeof CRAFTS[number]; language: string; attribution: string; terms_name: string;
  tested: boolean; difficulty: string; terminology: string;
  /** Since version 14: a version is words, or a PDF, or pictures; whether it is a remix, and what it allows. */
  instructions?: 'text' | 'pdf' | 'images'; remix_of?: boolean; allows?: { remix: boolean; publish: boolean };
  /** Since version 20: a written pattern goes with it. A member's list says whether; a version shown in full says which. */
  native?: boolean | PassedOn | null;
  charts?: PassedChart[];
  /** ST-179: whether its card can show a picture (communityCover), and the day it was added to the catalog. */
  cover?: boolean; cover_tag?: string; shared?: string;
}
export interface Entry extends Facts { mine: Mine | null }
/** A member's look also says whether a member contributed it. */
export type Contributed = { contributed?: boolean };
export interface Full { content: string; format: TextFormat; details: Details; permission: string; terms: string; lineage?: LineageStep[]; files?: SnapshotFile[] }
export type Preview = Entry & Full & Contributed;

/** An entry as administrators see it, with its newest version. */
export interface Managed extends Facts {
  origin: 'shipped' | 'curated'; state: 'draft' | 'published' | 'archived'; revision: number; published_version: number | null; updated_at: string;
  /** Sent by a member and approved: it changes only when they send an update. */
  contributed?: boolean; author_withdrawn?: boolean;
}
export type ManagedFull = Managed & Full & { versions: { number: number; seed_version: number | null; title: string; created_at: string; created_by: string }[] };
export interface Written {
  title: string; summary: string; content: string; format: 'plain' | 'markdown'; craft: string; language: string; details: Details; tested: boolean;
  attribution: string; permission: string; terms_name: string; terms: string;
}
/** Never empty: a pattern without one of these is not offered to anybody. */
export const NEEDED = ['title', 'summary', 'content', 'attribution', 'permission', 'terms_name', 'terms'] as const;

const at = (id: string) => id.split('/').map(encodeURIComponent).join('/');

export const browse = () => request<{ entries: Entry[] }>('GET', '/community').then(answer => answer.entries);
/** ST-167: what may narrow a page of the catalog, and what the whole offered catalog holds to narrow it by. */
export type Facet = 'craft' | 'difficulty' | 'language' | 'terminology';
export interface CatalogPage { entries: Entry[]; next: string | null; total: number; facets: Partial<Record<Facet, string[]>> }
/** ST-167: one page of the catalog, narrowed by the server. A POST, so the words are in no address. */
export const browsePage = (body: { limit: number; after?: string; words?: string } & Partial<Record<Facet, string>>) =>
  request<CatalogPage>('POST', '/community/page', body);
export const preview = (id: string) => request<Preview>('GET', `/community/entries/${at(id)}`);
/** The same `operation_id` again never makes a second copy. `version` is the one the person has looked at. */
export const adopt = (operation_id: string, entry_id: string, version: number) =>
  request<Mine & { created: boolean; native_revision_id?: string | null; content_revision_id?: string }>('POST', '/community/adoptions', { operation_id, entry_id, version }, 60_000);
/** The written pattern of the version offered now, below /api: for members, or for guests when they may. */
export const communityNative = (id: string, guest = false) => `/${guest ? 'public/' : ''}community/native/${at(id)}`;

export const manageAll = () => request<{ entries: Managed[] }>('GET', '/admin/community').then(answer => answer.entries);
export const manageOne = (id: string) => request<ManagedFull>('GET', `/admin/community/entries/${at(id)}`);
/** `key` names the new entry, so that sending it again after a lost answer makes one. */
export const create = (key: string, written: Written) => request<ManagedFull>('POST', '/admin/community', { key, ...written }, 60_000);
export const edit = (id: string, revision: number, written: Written) =>
  request<ManagedFull>('PUT', `/admin/community/entries/${at(id)}`, { revision, ...written }, 60_000);
export const setState = (id: string, body: { revision: number; action: 'publish' | 'archive' | 'restore'; version?: number }) =>
  request<ManagedFull>('PUT', `/admin/community/state/${at(id)}`, body);

/** Nobody knows whether the server did it. Asking again is safe. */
export const isUnsure = (error: unknown) => isUnreachable(error) || isOver(error);
const OWN = new Set(['community_not_found', 'community_changed', 'community_copy_deleted', 'community_stale', 'community_full', 'operation_reused']);

/** What went wrong, in words for the person. */
export function explain(error: unknown, t: Translate, unsure = 'communityUnsure'): string {
  if (isUnsure(error)) return t(unsure);
  if (!(error instanceof ApiError)) return t('projectActionFailed');
  if (error.code === 'community_incomplete' && Array.isArray(error.detail.fields)) {
    return fill(t('communityError_incomplete'), { fields: error.detail.fields.map(field => t(`communityField_${field}`)).join(', ') });
  }
  if (['text_too_large', 'unreadable_text', 'invalid_details', 'invalid_url'].includes(error.code)) return t(`libraryError_${error.code}`);
  return t(OWN.has(error.code) ? `communityError_${error.code}` : 'projectActionFailed');
}
