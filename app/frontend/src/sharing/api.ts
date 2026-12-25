/** Sharing a stock item or one version of a pattern with one person, read only. Online only: nothing of it is kept in this browser. */
import { ApiError, fetchFile, isOver, isUnreachable, request } from '../projects/api.ts';
import { fill, type Translate } from '../projects/text.ts';
import { previewUrl } from '../utils/preview.mjs';
import type { LineageStep } from '../publishing/api.ts';
import { nativeProblem } from '../library/native.ts';
import type { PassedOn } from '../library/PassedOn.tsx';
import type { ChartChosen, PassedChart } from '../library/PassedCharts.tsx';

export const ITEM_FIELDS = ['category', 'brand', 'colour', 'dye_lot', 'fibre', 'weight_class', 'skein', 'gauge', 'hook', 'quantity', 'picture'] as const;
export type ItemField = typeof ITEM_FIELDS[number];
/** `publish`: on Community, with the credit the owner chose; it needs `derive`. Older shares never have it. */
export const RIGHTS = ['copy', 'derive', 'republish', 'publish'] as const;
export type Right = typeof RIGHTS[number];
export type Rights = Record<Right, boolean>;
export type Basis = 'unknown' | 'own_work' | 'permitted' | 'community' | 'shared_copy' | 'remix';

export interface Mine { name: string; sharing: number; shared_with_me: number }
export interface ShownItem { type: string; name: string; [field: string]: string | boolean | null }
export interface SharedFile { id: string; role: 'text' | 'pdf' | 'image' | 'page' | 'thumbnail'; position: number; filename: string; media_type: string; size: number }
export interface ShownPattern {
  title: string; description: string; file_type: string; version: number; details: Record<string, string>; text_format: string; files: SharedFile[];
}
/** The terms of the Community version a pattern was made from. */
export interface CommunityTerms { title: string; version: number; attribution: string; permission: string; terms_name: string; terms: string; tested: boolean; language: string }
/** One earlier step of a pattern that was shared on: by whom, on which terms, and the step before it. */
export interface Step {
  title: string; version: number; shared_by: string; credit: { designer?: string; source_name?: string; source_url?: string };
  basis: Basis; statement: string; rights: Rights; community: CommunityTerms | null; earlier: Step | null;
  /** Instead of all of the above: a remix was shared here, and this is its own chain. */
  remix?: LineageStep[];
}
/** What a pattern brought along when it was shared: Community terms, or the history of a copy that was shared on. */
export interface Inherited { community?: CommunityTerms | null; earlier?: Step | null; remix?: LineageStep[] }
/** What the person it is shared with sees. The owner's preview is exactly this. */
export interface Shown {
  id: string | null; kind: 'item' | 'pattern'; from: string; shared_at: string;
  item?: ShownItem; pattern?: ShownPattern; rights?: Rights & { view: true }; basis?: Basis; statement?: string; inherited?: Inherited | null; copy?: string | null;
  public_credit?: string;
  /** What Community may show of this version with a published remix, as its owner allowed it. */
  public_reference?: PublicReference;
  /** A written pattern that goes with it (ADR-032): in a preview with its document, for the person its hash and size. */
  native?: PassedOn;
  charts?: PassedChart[];
}
export interface PublicReference { title?: string; designer?: string; source_name?: string; source_url?: string; conditions?: string }
export interface Received {
  id: string; kind: 'item' | 'pattern'; from: string; shared_at: string; title: string; type?: string; version?: number; rights?: Rights;
  /** ST-187: a pattern's picture (a file of the shared version), and the folder of one's own it was put in. */
  cover?: string | null; folder_id?: string | null;
  /** ST-188: what a shared pattern is made of, for its card's badge. */
  file_type?: 'pdf' | 'images' | 'text' | null;
}
export interface Made {
  id: string; kind: 'item' | 'pattern'; title: string; to: string; state: 'active' | 'ended'; ended_by: string; created_at: string; ended_at: string | null;
  replaces: string | null; item_id?: string; fields?: ItemField[]; recipe_id?: string; version?: number; rights?: Rights; basis?: Basis; statement?: string;
  public_credit?: string;
  /** Whether a written pattern went with it. */
  native?: boolean;
  charts?: number;
}
/** What the owner chose. A pattern has rights, an item has fields. */
export interface Choice {
  kind: 'item' | 'pattern'; id: string; recipient: string; fields?: ItemField[]; rights?: Partial<Rights>; basis?: Basis; statement?: string; public_credit?: string;
  public_conditions?: string;
  native?: { revision: string; explanations: Record<string, string> };
  charts?: ChartChosen[];
}

export const mine = () => request<Mine>('GET', '/sharing/me');
export const chooseName = (name: string) => request<Mine>('PUT', '/sharing/name', { name });
/** Ends every share, both ways. */
export const giveUpName = () => request<Mine>('DELETE', '/sharing/name');
export const find = (name: string) => request<{ name: string }>('POST', '/sharing/find', { name });
export const preview = (choice: Choice) => request<{ recipient: string; expect: number | string; shown: Shown }>('POST', '/sharing/preview', choice, 60_000);
/** The same `operation_id` again makes no second share. `expect` is what preview() answered. */
export const share = (operation_id: string, expect: number | string, choice: Choice) =>
  request<{ share: Made; created: boolean }>('POST', '/shares', { ...choice, operation_id, expect }, 60_000);
export const replace = (id: string, operation_id: string, expect: number | string, choice: Omit<Choice, 'kind' | 'id' | 'recipient'>) =>
  request<{ share: Made; created: boolean }>('POST', `/shares/${encodeURIComponent(id)}/replace`, { ...choice, operation_id, expect }, 60_000);
export const made = () => request<{ shares: Made[] }>('GET', '/shares').then(answer => answer.shares);
export const end = (id: string) => request<Made>('POST', `/shares/${encodeURIComponent(id)}/end`);
export const received = () => request<{ shared: Received[] }>('GET', '/shared').then(answer => answer.shared);
export const open = (id: string) => request<Shown>('GET', `/shared/${encodeURIComponent(id)}`);
export const remove = (id: string) => request<{ removed: string }>('POST', `/shared/${encodeURIComponent(id)}/remove`);
export const copy = (id: string, operation_id: string) =>
  request<{ recipe_id: string; share_id: string; created: boolean; native_revision_id?: string | null; content_revision_id?: string }>('POST', `/shared/${encodeURIComponent(id)}/copy`, { operation_id }, 120_000);

const filePath = (share: string, file: string) => `/shared/${encodeURIComponent(share)}/files/${encodeURIComponent(file)}`;
/** For an <img> or a link. In an administrator's preview the browser's own session is the administrator's, so the
 * address carries the preview, as every other picture's does (ST-188). */
export const fileAddress = (share: string, file: string) => previewUrl(`/api${filePath(share, file)}`);
/** The written pattern that went with a share, below /api. */
export const nativeAddress = (share: string) => `/shared/${encodeURIComponent(share)}/native`;
export const pictureAddress = (share: string) => previewUrl(`/api/shared/${encodeURIComponent(share)}/picture`);
/** The words of a shared version. Asked with the same visit as everything else, so that an answer for somebody before is dropped. */
export const fileText = (share: string, file: string) => fetchFile(filePath(share, file)).then(found => found.data.text());

/** Nobody knows whether the server did it. Asking again with the same request is safe. */
export const isUnsure = (error: unknown) => isUnreachable(error) || isOver(error);
const OWN = new Set(['share_name_invalid', 'share_name_taken', 'share_name_unknown', 'share_account_username', 'share_self', 'share_name_needed', 'share_lookups', 'share_not_found',
  'share_changed', 'share_exists', 'share_ended', 'share_not_permitted', 'share_basis_fixed', 'rights_not_allowed', 'share_statement_needed',
  'share_copy_not_allowed', 'share_copy_deleted', 'operation_reused', 'item_not_found', 'item_archived', 'pattern_not_found', 'pattern_not_ready',
  'share_publish_needs_derive', 'share_public_credit_needed', 'share_reference_private', 'share_public_conditions_needed']);

/** What went wrong, in words for the person. */
export function explain(error: unknown, t: Translate, unsure = 'shareUnsure'): string {
  if (isUnsure(error)) return t(unsure);
  if (!(error instanceof ApiError)) return t('projectActionFailed');
  const native = nativeProblem(error, t);
  if (native) return native;
  if (error.code === 'rights_not_allowed' && Array.isArray(error.detail.rights)) {
    return fill(t('shareError_rights_not_allowed'), { rights: error.detail.rights.map(right => t(`shareRight_${right}`)).join(', ') });
  }
  return t(OWN.has(error.code) ? `shareError_${error.code}` : 'projectActionFailed');
}
