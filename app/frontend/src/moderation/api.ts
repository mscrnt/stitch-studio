/** Blocking, reporting and, for administrators, the review of reports. Online only: nothing of it is kept in this browser. */
import { ApiError, request } from '../projects/api.ts';
import { type Translate } from '../projects/text.ts';
import { isUnsure } from '../social/api.ts';

const at = encodeURIComponent;

// ── Blocking ─────────────────────────────────────────────────────────────────

/** One person one blocked: the name one saw then, never more. */
export interface Block { handle: string; label: string; since: string }
export type Target = { person: string } | { share: string };
export const blocks = () => request<{ blocks: Block[]; most: number }>('GET', '/social/blocks');
/** Blocking somebody who is blocked already answers the same. */
export const block = (target: Target) => request<{ block: Block; blocks: Block[] }>('POST', '/social/blocks', { target });
export const unblock = (handle: string) => request<{ blocks: Block[] }>('DELETE', `/social/blocks/${at(handle)}`);

// ── Reports ──────────────────────────────────────────────────────────────────

export type ReportKind = 'post' | 'comment' | 'profile' | 'share';
/** What a reporter sees of their own report. */
export interface MyReport { id: string; kind: ReportKind; reason: string | null; created_at: string; disposition: 'open' | 'dismissed' | 'actioned'; decided_at: string | null }
export interface MyReports { reports: MyReport[]; limits: { reason: number; open: number; per_hour: number } }
/** The same `op_id` again answers the first report. */
export const sendReport = (body: { op_id: string; kind: ReportKind; subject: string; reason: string }) =>
  request<{ report: MyReport; created: boolean }>('POST', '/reports', body, 60_000);
export const myReports = () => request<MyReports>('GET', '/reports');
export const REASON = 2000;

// ── Review, for administrators ───────────────────────────────────────────────

export type Action = 'dismiss' | 'hide' | 'end_grant';
export type SourceNow = 'same' | 'changed' | 'hidden' | 'withdrawn' | 'off' | 'ended' | 'gone';
export interface Listed {
  id: string; kind: ReportKind; state: 'open' | 'closed'; outcome: 'dismissed' | 'hidden' | 'grant_ended' | null; created_at: string; decided_at: string | null;
  purge_after: string | null; purged: boolean; version: number; source_now?: SourceNow;
}
export interface EvidenceFile { position: number; role: 'picture' | 'avatar' | 'item_picture' | 'pattern_file'; size: number; media_type: string; filename: string }
export interface Detail extends Listed {
  source_now: SourceNow; subject_version: number; reason: string; evidence: Record<string, unknown>; files: EvidenceFile[]; note: string | null; actions: Action[];
}
export interface Hold { id: string; kind: 'post' | 'comment' | 'profile'; created_at: string; report_id: string | null }

export const queue = (state: 'open' | 'closed') => request<{ reports: Listed[]; days: number }>('GET', `/admin/reports?state=${state}`);
export const detail = (id: string) => request<Detail>('GET', `/admin/reports/${at(id)}`);
/** Read by the server anew every time, and not kept by the browser. */
export const fileAddress = (id: string, position: number) => `/api/admin/reports/${at(id)}/files/${position}`;
export const decide = (id: string, body: { report_version: number; subject_version: number; action: Action; reason: string }) =>
  request<Detail>('POST', `/admin/reports/${at(id)}/decision`, body);
export const purge = (id: string) => request<Listed>('POST', `/admin/reports/${at(id)}/purge`);
export const holds = () => request<{ holds: Hold[] }>('GET', '/admin/holds');
export const lift = (id: string, reason: string) => request<{ holds: Hold[] }>('POST', `/admin/holds/${at(id)}/lift`, { reason });
export const NOTE = 1000;

const OWN = new Set(['social_person_not_found', 'block_self', 'blocks_full', 'report_subject_not_found', 'report_limit', 'report_open', 'report_too_large',
  'report_file_missing', 'operation_reused', 'report_not_found', 'report_decided', 'report_source_changed', 'stale', 'hold_not_found', 'admin_required']);

/** What went wrong, in words for the person. */
export function explain(error: unknown, t: Translate, unsure = 'socialUnsure'): string {
  if (isUnsure(error)) return t(unsure);
  if (!(error instanceof ApiError)) return t('projectActionFailed');
  return t(OWN.has(error.code) ? `moderationError_${error.code}` : 'projectActionFailed');
}
