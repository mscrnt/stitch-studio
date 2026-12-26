/** Remixes and Community submissions. Online only: nothing of it is kept in this browser. */
import { ApiError, isOver, isUnreachable, request } from '../projects/api.ts';
import { previewUrl } from '../utils/preview.mjs';
import type { Translate } from '../projects/text.ts';
import type { Details } from '../library/api.ts';
import type { TextFormat } from '../projects/types.ts';
import { nativeProblem } from '../library/native.ts';
import type { PassedOn } from '../library/PassedOn.tsx';
import type { ChartChosen, PassedChart } from '../library/PassedCharts.tsx';

/** One step of where a pattern comes from, oldest first. `shared_by` only for the owner of a remix: never shown to others. */
export interface LineageStep {
  kind: 'community' | 'shared' | 'remix'; title?: string; version?: number; by?: string; shared_by?: string;
  credit: Record<string, string>; terms_name?: string; terms?: string; statement?: string; changes?: string; tested: boolean;
  /** Of a shared step: the conditions of its permission that its owner gave for a published remix. */
  conditions?: string;
}
export type Source = { community: string; version: number } | { share: string } | { recipe: string };
export interface Check {
  allowed: boolean; basis: string; title: string; version: number; publish: boolean; lineage: LineageStep[]; why?: string;
  /** A shared or Community version that brings a written pattern along: it goes into the remix as it was passed on. */
  native?: boolean;
}
export interface Remix {
  depth: number; credit: string; changes: string; created_at: string; source_version: number; from: 'community' | 'share' | 'own';
  rights: Record<string, boolean>; lineage: LineageStep[];
}
type NativeChoiceBody = { revision: string; explanations: Record<string, string> };
export interface Others { remix: boolean; publish: boolean }
export interface Choices {
  recipe: string; basis?: 'own_work' | 'permitted'; statement?: string; credit: string; summary: string; craft: string; language: string;
  terms_name: string; terms: string; others_may: Others; target_entry?: string;
  /** One's own written pattern, chosen explicitly (ADR-032). */
  native?: NativeChoiceBody;
  charts?: ChartChosen[];
}
export interface SnapshotFile { position: number; role: 'pdf' | 'image'; size: number; media_type: string; filename: string }
export interface Snapshot {
  title: string; summary: string; content: string; format: TextFormat; craft: string; language: string; attribution: string; permission: string;
  terms_name: string; terms: string; instructions: 'text' | 'pdf' | 'images'; details: Details; lineage: LineageStep[]; others_may: Others;
  basis: string; target_entry: string | null; files: SnapshotFile[];
  /** The written pattern that goes or went with it: with its document in a preview. */
  native?: PassedOn | null;
  charts?: PassedChart[];
}
export type State = 'pending' | 'changes_requested' | 'rejected' | 'withdrawn' | 'approved';
export interface Round { number: number; outcome: string | null; feedback: string | null; created_at: string; decided_at: string | null; kept: boolean }
export interface Submission {
  id: string; state: State; round: number; version: number; title: string; created_at: string; updated_at: string; closed_at: string | null;
  purge_after: string | null; purged: boolean; entry_id: string | null; entry_version: number | null; update_of: string | null; has_pattern: boolean; recipe_id: string | null;
  rounds: Round[]; shown?: Snapshot | null;
}
export interface Contributed { id: string; title: string; published_version: number | null; offered: boolean; withdrawn: boolean }
export interface Reviewed {
  id: string; state: State; round: number; version: number; created_at: string; updated_at: string; title: string; update_of: string | null;
  contributor_active: boolean; entry_id: string | null; purged: boolean; shown?: Snapshot | null; content_sha256?: string | null;
  /** For an update: whether the entry is still as its contributor saw it when they sent this round. */
  target_current?: boolean | null;
  earlier?: { number: number; outcome: string | null; feedback: string | null; decided_at: string | null }[];
}
export type Action = 'approve' | 'request_changes' | 'reject';

const at = (id: string) => encodeURIComponent(id);
const path = (id: string) => id.split('/').map(encodeURIComponent).join('/');

export const check = (source: Source) => request<Check>('POST', '/remixes/check', { source }, 60_000);
/** The same `op_id` again never makes a second remix. */
export const remix = (op_id: string, source: Source, title: string, credit: string, changes: string, native?: NativeChoiceBody, charts?: ChartChosen[]) =>
  request<{ recipe_id: string; created: boolean; remix: Remix; native_revision_id?: string | null; content_revision_id?: string }>('POST', '/remixes',
    { op_id, source, title, credit, changes, ...(native ? { native } : {}), ...(charts ? { charts } : {}) }, 120_000);

export const preview = (choices: Choices) =>
  request<{ shown: Snapshot; expect: string; audience: { members: boolean; guests: boolean } }>('POST', '/publishing/preview', choices, 120_000);
export const submit = (op_id: string, expect: string, choices: Choices) =>
  request<{ submission: Submission; created: boolean }>('POST', '/publishing/submissions', { ...choices, op_id, expect, confirm: true }, 120_000);
export const resubmit = (id: string, op_id: string, version: number, expect: string, choices: Choices) =>
  request<{ submission: Submission; created: boolean }>('POST', `/publishing/submissions/${at(id)}/resubmit`, { ...choices, op_id, version, expect, confirm: true }, 120_000);
export const mine = () => request<{ submissions: Submission[]; days: number }>('GET', '/publishing/submissions');
export const mineOne = (id: string) => request<Submission>('GET', `/publishing/submissions/${at(id)}`);
export const withdraw = (id: string, version: number) => request<{ submission: Submission }>('POST', `/publishing/submissions/${at(id)}/withdraw`, { version });
export const forget = (id: string) => request<{ submission: Submission }>('POST', `/publishing/submissions/${at(id)}/forget`);
export const contributed = () => request<{ entries: Contributed[] }>('GET', '/publishing/entries').then(answer => answer.entries);
export const withdrawEntry = (id: string) => request<{ entry_id: string; withdrawn: boolean }>('POST', `/publishing/entries/withdraw/${path(id)}`, { confirm: true });
export const EXPORT_ADDRESS = '/api/publishing/export';

export const queue = (state: State = 'pending') => request<{ submissions: Reviewed[]; days: number }>('GET', `/admin/submissions?state=${state}`);
export const detail = (id: string) => request<Reviewed>('GET', `/admin/submissions/${at(id)}`);
export const decide = (id: string, version: number, round: number, action: Action, feedback: string) =>
  request<Reviewed>('POST', `/admin/submissions/${at(id)}/decision`, { version, round, action, feedback }, 120_000);

/** A file of a snapshot, for its contributor or for administrators. */
export const snapshotFile = (id: string, round: number, position: number, admin = false) =>
  `/api/${admin ? 'admin' : 'publishing'}/submissions/${at(id)}/files/${round}/${position}`;
/** A file of a published Community version, for members or, when they may, guests. */
/** The written pattern of a round, for its contributor or for administrators: below /api. */
export const snapshotNative = (id: string, round: number, admin = false) => `/${admin ? 'admin' : 'publishing'}/submissions/${at(id)}/native/${round}`;
export const communityFile = (entry: string, position: number, guest = false) => `/api/${guest ? 'public/' : ''}community/files/${position}/${path(entry)}`;
/** ST-179: the picture of a Community pattern's card: its first picture, or the first page of its PDF. ST-193: with the
 * picture's own mark (cover_tag), the browser keeps it a day without asking again; another picture has another address. */
export const communityCover = (entry: string, guest = false, tag?: string) =>
  previewUrl(`/api/${guest ? 'public/' : ''}community/covers/${path(entry)}${tag ? `?v=${encodeURIComponent(tag)}` : ''}`);   // an administrator's preview signs in as the member

export const isUnsure = (error: unknown) => isUnreachable(error) || isOver(error);
const OWN = new Set([
  'remix_not_permitted', 'remix_lineage_too_long', 'remix_deleted', 'operation_reused', 'community_changed', 'community_not_found', 'share_not_found',
  'pattern_not_found', 'publication_basis_needed', 'publication_basis_fixed', 'publication_statement_needed', 'publication_not_permitted',
  'publication_credit_missing', 'publication_changed', 'publication_too_large', 'publication_file_missing', 'publication_no_instructions',
  'publication_no_title', 'publication_confirm_needed', 'submission_limit', 'submission_not_found', 'submission_not_open', 'submission_not_closed',
  'submission_feedback_needed', 'submission_contributor_inactive', 'submission_rounds', 'submission_pattern_gone', 'submission_purged',
  'submission_target_gone', 'remix_incomplete', 'stale', 'text_too_large', 'unreadable_text',
  'publication_credit_private', 'publication_reference_private', 'publication_private_reference', 'submission_target_changed', 'account_not_active',
  'publication_terms_private',
]);

/** What went wrong, in words for the person. */
export function explain(error: unknown, t: Translate, unsure = 'publishUnsure'): string {
  if (isUnsure(error)) return t(unsure);
  if (!(error instanceof ApiError)) return t('projectActionFailed');
  const native = nativeProblem(error, t);
  if (native) return native;
  return t(OWN.has(error.code) ? `publishError_${error.code}` : 'projectActionFailed');
}
