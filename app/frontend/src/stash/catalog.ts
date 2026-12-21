/**
 * The shared barcode catalog: approved product descriptions, one's own suggestions, and for administrators the review and
 * imports. Online only: nothing of it is kept on the device. Every answer is for the person and library that asked
 * (projects/api.ts drops one that arrives after a switch), and a change carries its own op_id, so sending it again counts once.
 */
import { ApiError, isOver, isUnreachable, newId, request, send } from '../projects/api.ts';
import type { Translate } from '../projects/text.ts';
import type { BarcodeType } from './barcode.ts';
import type { Lot } from './api.ts';

export * from './catalogFacts.ts';
import type { Described, Facts } from './catalogFacts.ts';

/** An approved description, as every member may see it: never who proposed or approved it. */
export interface Reference extends Described {
  entry_id: string; revision: number; reading?: BarcodeType; archived?: boolean;
  /** The fields of a new lot that it fills in. */
  lot?: Partial<Record<keyof Lot, string>>;
}
export const catalogPicture = (item: Reference) => request<{picture:string}>('POST',`/catalog/entries/${encodeURIComponent(item.entry_id)}/picture`,{revision:item.revision});
export type SuggestionState = 'pending' | 'approved' | 'rejected' | 'withdrawn';
export interface Suggestion {
  id: string; kind: 'new' | 'correction'; state: SuggestionState; round: number; version: number; entry_id: string | null;
  base_revision: number | null; published_revision: number | null; entry_revision: number | null; stale: boolean; name: string;
  barcode: string; barcode_type: BarcodeType | ''; created_at: string; updated_at: string; closed_at: string | null; purge_after: string | null;
  purged: boolean; fields?: Described | null; reading?: BarcodeType;
  rounds: { number: number; outcome: string | null; feedback: string | null; created_at: string; decided_at: string | null; kept: boolean; fields?: Described | null }[];
}
export interface Reviewed {
  id: string; kind: 'new' | 'correction'; state: SuggestionState; round: number; version: number; number: string; entry_id: string | null;
  base_revision: number | null; published_revision: number | null; created_at: string; updated_at: string; name: string; barcode: string;
  contributor_active: boolean; purged: boolean; current_revision: number | null; stale: boolean;
  fields?: Described | null; current?: (Described & { revision: number; archived: boolean }) | null;
  earlier?: { number: number; outcome: string | null; feedback: string | null; decided_at: string | null }[];
}
export interface Entry {
  id: string; number: string; state: 'active' | 'archived'; revision: number; created_at: string; updated_at: string; archived_at: string | null;
  fields: Described;
  revisions?: { revision: number; fields: Described; approved_at: string; origin: 'submission' | 'import'; import_id: string | null; import_row: number | null }[];
}
export type ImportState = 'uploaded' | 'previewed' | 'confirmed' | 'expired' | 'discarded';
export type Relation = 'new' | 'same' | 'differs' | 'archived' | 'invalid' | 'duplicate';
export interface ImportRow {
  row: number; number: string | null; fields: Described | null; issues: { field: string; code: string }[]; relation: Relation;
  entry_id: string | null; base_revision: number | null; outcome: 'published' | 'unchanged' | 'kept' | 'skipped' | null; revision: number | null;
}
export interface Import {
  id: string; state: ImportState; version: number; label: string | null; size: number; rows: number; columns: string[] | null;
  mapping: { mapping: Record<string, number>; units: Record<string, string>; kind: string } | null; preview_sha256: string | null;
  counts: Partial<Record<Relation, number>> & { outcomes?: Record<string, number> }; created_at: string; expires_at: string | null;
  confirmed_at: string | null; raw_purge_after: string | null; purged: boolean; sample?: string[][]; rows_shown?: ImportRow[];
}
export interface Imports {
  imports: Import[]; limits: { bytes: number; rows: number; columns: number; cell: number; open: number };
  fields: string[]; units: Record<string, string[]>;
}

const at = encodeURIComponent;
type Sent = { submission: Suggestion; created: boolean };

export const suggest = (op_id: string, body: { kind: 'new' | 'correction'; barcode: string; barcode_type: string; fields: Facts; entry_id?: string; base_revision?: number }) =>
  request<Sent>('POST', '/catalog/submissions', { ...body, op_id, confirm: true });
export const change = (id: string, op_id: string, body: { version: number; barcode: string; barcode_type: string; fields: Facts; base_revision?: number }) =>
  request<Sent>('PUT', `/catalog/submissions/${at(id)}`, { ...body, op_id, confirm: true });
export const withdraw = (id: string, op_id: string, version: number) =>
  request<{ submission: Suggestion }>('POST', `/catalog/submissions/${at(id)}/withdraw`, { op_id, version });
export const forget = (id: string) => request<{ submission: Suggestion }>('DELETE', `/catalog/submissions/${at(id)}`);
export const mine = () => request<{ submissions: Suggestion[]; days: number }>('GET', '/catalog/submissions');
export const reference = (entry: string) => request<Reference>('GET', `/catalog/entries/${at(entry)}`);
export const EXPORT_ADDRESS = '/api/catalog/submissions/export';

export const queue = (state: 'pending' | 'closed') => request<{ submissions: Reviewed[]; days: number }>('GET', `/admin/catalog/submissions?state=${state}`);
export const detail = (id: string) => request<Reviewed>('GET', `/admin/catalog/submissions/${at(id)}`);
export const decide = (id: string, op_id: string, body: { version: number; round: number; expect_revision: number; action: 'approve' | 'reject'; feedback: string }) =>
  request<Reviewed>('POST', `/admin/catalog/submissions/${at(id)}/decision`, { ...body, op_id }, 60_000);
export const entries = (q: string, state: '' | 'active' | 'archived') =>
  request<{ entries: Entry[]; total: number }>('GET', `/admin/catalog/entries?${new URLSearchParams({ q, state })}`);
export const entry = (id: string) => request<Entry>('GET', `/admin/catalog/entries/${at(id)}`);
export const offer = (id: string, op_id: string, revision: number, archived: boolean) =>
  request<Entry>('POST', `/admin/catalog/entries/${at(id)}/${archived ? 'archive' : 'restore'}`, { op_id, revision });

export const imports = () => request<Imports>('GET', '/admin/catalog/imports');
export const importOne = (id: string) => request<Import>('GET', `/admin/catalog/imports/${at(id)}`);
export function uploadImport(file: File, op_id: string): Promise<Import> {
  const body = new FormData();
  body.append('file', file, file.name);
  body.append('op_id', op_id);
  return send<Import>('/admin/catalog/imports', body);
}
export const previewImport = (id: string, op_id: string, body: { version: number; mapping: Record<string, number>; units: Record<string, string>; kind: string }) =>
  request<Import>('POST', `/admin/catalog/imports/${at(id)}/preview`, { ...body, op_id }, 120_000);
export const importRows = (id: string, offset: number, relation = '') =>
  request<{ rows: ImportRow[] }>('GET', `/admin/catalog/imports/${at(id)}/rows?${new URLSearchParams({ offset: String(offset), relation })}`);
export const confirmImport = (id: string, op_id: string, body: { preview_sha256: string; skip_problem_rows: boolean; replace: number[] }) =>
  request<Import>('POST', `/admin/catalog/imports/${at(id)}/confirm`, { ...body, op_id }, 120_000);
export const discardImport = (id: string) => request<Import>('DELETE', `/admin/catalog/imports/${at(id)}`);

// ── Saying what went wrong ───────────────────────────────────────────────────

export const isUnsure = (error: unknown) => isUnreachable(error) || isOver(error);
const OWN = new Set([
  'catalog_confirm_needed', 'catalog_field_not_allowed', 'catalog_field_invalid', 'invalid_barcode', 'ambiguous_barcode', 'catalog_exists',
  'catalog_stale', 'catalog_unchanged', 'catalog_submission_open', 'catalog_submission_limit', 'catalog_submission_not_found',
  'catalog_submission_not_open', 'catalog_submission_not_closed', 'catalog_submission_rounds', 'catalog_submission_purged', 'catalog_other_product',
  'catalog_not_found', 'catalog_feedback_needed', 'catalog_author_inactive', 'operation_reused', 'stale', 'account_not_active', 'admin_required',
  'catalog_import_encoding', 'catalog_import_unreadable', 'catalog_import_empty', 'catalog_import_columns', 'catalog_import_rows', 'catalog_import_cell',
  'catalog_import_too_large', 'catalog_import_limit', 'catalog_import_gone', 'catalog_import_closed', 'catalog_import_stale', 'catalog_import_problems',
  'catalog_import_replace', 'catalog_import_mapping', 'catalog_import_unit_needed', 'catalog_import_not_found',
]);

/** What went wrong, in words for the person. */
export function explain(error: unknown, t: Translate, unsure = 'catalogUnsure'): string {
  if (isUnsure(error)) return t(unsure);
  if (!(error instanceof ApiError)) return t('projectActionFailed');
  return OWN.has(error.code) ? t(`catalogError_${error.code}`) : t('projectActionFailed');
}

/** One id per change the person means, kept while its answer is unknown, so that sending it again counts once. */
export function operations() {
  const kept = new Map<string, string>();
  return {
    of: (key: string) => kept.get(key) ?? (kept.set(key, newId()), kept.get(key)!),
    done: (key: string) => kept.delete(key),
  };
}
