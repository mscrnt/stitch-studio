/** Accounts and backups: what the server offers, and its refusals in the person's language. */
import { authHeaders } from '../utils/api.js';
import { ApiError, request } from '../projects/api.ts';
import type { Translate } from '../projects/text.ts';
import type { Profile } from '../offline/store.ts';
import { isCurrent, shownVisit, visitHeaders } from '../offline/visit.ts';

export interface SignedIn { token: string; user: Profile & { must_change_password: boolean } }
export interface Account {
  id: string; username: string; email: string;
  /** What this person has shown to be theirs, or ''. It can be another address than the one above. */
  verified_email: string; is_admin: boolean; created_date: string; active: boolean; two_factor: boolean;
  /** Only who is 'active' was let in. The others are requests. */
  admission: 'active' | 'pending' | 'rejected';
  /** Set while the account still has a temporary password, also after it expired. */
  temporary_until: string | null;
}
export interface Temporary { temporary_password: string; temporary_until: string }

/** path: only the folder, because the names of files can be about somebody's pattern. */
export interface Lost { path: string; problem: 'missing' | 'damaged' | 'unusable_name'; count: number }
export interface Run {
  id: string; kind: 'manual' | 'scheduled'; status: 'running' | 'succeeded' | 'incomplete' | 'failed'; started_at: string; finished_at: string | null;
  captured_at: string | null; size: number; sha256: string; problem: string; file_name: string; available: boolean; removed: boolean; problems: Lost[]; problem_count: number;
}
export interface Backups {
  schedule: 'off' | 'daily' | 'weekly'; keep_days: number; next_at: string | null; running: boolean; last_success: Run | null; runs: Run[]; included: string[]; excluded: string[];
}
export interface Preview {
  id: string; captured_at: string; size: number; files: number; schema_version: number; accounts: number; administrators: number; patterns: number; projects: number;
  yarns: number; stock_items: number; problem_count: number; problems: Lost[]; can_restore: boolean; included: string[]; excluded: string[];
}

/**
 * For the pages where somebody signs in. Unlike request(), it does not say whose window this is:
 * on top of open work, another person may be the one who signs in.
 */
export async function ask<T>(method: string, path: string, body: unknown, timeout = 20_000): Promise<T> {
  let response: Response;
  try {
    response = await window.fetch(`/api${path}`, {
      method, credentials: 'include', headers: { 'Content-Type': 'application/json', ...authHeaders() }, body: JSON.stringify(body), signal: AbortSignal.timeout(timeout),
    });
  } catch { throw new ApiError(0, 'unreachable', 'No connection'); }
  const data = await response.json().catch(() => null);
  if (response.ok && data) return data as T;
  if (!data?.detail) throw new ApiError(0, 'unreachable', response.statusText);   // not an answer from Stitch Studio
  throw new ApiError(response.status, data.detail.code ?? `http_${response.status}`, data.detail.message ?? String(data.detail));
}

export function problemText(t: Translate, error: unknown): string {
  const code = error instanceof ApiError ? error.code : '';
  const text = t(`household_${code}`);
  return text === `household_${code}` ? t('householdFailed') : text;
}

/** Times from the server are in UTC, some of them without saying so. */
export const when = (time: string, language: string) =>
  new Date(/Z|[+-]\d\d:\d\d$/.test(time) ? time : `${time}Z`).toLocaleString(language, { dateStyle: 'medium', timeStyle: 'short' });
export const size = (bytes: number, language: string) => {
  const [value, unit] = bytes >= 1e9 ? [bytes / 1e9, 'GB'] : [Math.max(bytes / 1e6, 0.1), 'MB'];
  return `${value.toLocaleString(language, { maximumFractionDigits: 1 })} ${unit}`;
};

const at = (id: string) => `/admin/users/${encodeURIComponent(id)}`;
export const changePassword = (old_password: string, new_password: string) => request<SignedIn>('PUT', '/auth/change-password', { old_password, new_password });
export const listAccounts = () => request<Account[]>('GET', '/admin/users');
export const createAccount = (data: { username: string; email: string; is_admin: boolean }) => request<Account & Temporary>('POST', '/admin/users', data);
export const changeAccount = (id: string, change: { is_admin?: boolean; active?: boolean }) => request<Account>('PUT', at(id), change);
export const changeEmail = (id: string, email: string) => request('PUT', `${at(id)}/email`, { email });
export const resetPassword = (id: string) => request<Temporary>('PUT', `${at(id)}/reset-password`);
export const resetTwoFactor = (id: string) => request('DELETE', `/admin/2fa/${encodeURIComponent(id)}`);
export const deleteAccount = (id: string) => request('DELETE', at(id));
export const sendWelcome = (id: string) => request('POST', `${at(id)}/welcome-mail`, undefined, 60_000);
export const startTwoFactor = () => request<{ secret: string; qr_code: string }>('GET', '/auth/2fa/setup');
export const confirmTwoFactor = (code: string) => request('POST', '/auth/2fa/verify', { code });
export const stopTwoFactor = (password: string) => request('POST', '/auth/2fa/disable', { password });

const HOURS = 3_600_000;   // a large backup takes its time to send and to read
export const getBackups = () => request<Backups>('GET', '/admin/backups');
export const startBackup = () => request<{ id: string }>('POST', '/admin/backups');
export const configureBackups = (change: { schedule?: Backups['schedule']; keep_days?: number }) => request<Backups>('PUT', '/admin/backups/settings', change);
export const checkBackup = (id: string) => request<Preview>('POST', `/admin/backups/${encodeURIComponent(id)}/validate`, undefined, 2 * HOURS);
export const backupUrl = (id: string) => `/api/admin/backups/${encodeURIComponent(id)}/download`;

/** The file is the body itself. Neither the browser nor the server ever holds all of it in memory. */
export async function checkBackupFile(file: File, signal: AbortSignal): Promise<Preview> {
  const visit = shownVisit();
  const check = () => { if (!isCurrent(visit)) throw new ApiError(0, 'visit_over', ''); };
  check();
  let response: Response;
  try {
    response = await window.fetch('/api/admin/backups/validate', { method: 'POST', credentials: 'include', headers: { ...authHeaders(), ...visitHeaders(visit), 'Content-Type': 'application/zip' }, body: file, signal });
  } catch (error) {
    signal.throwIfAborted();
    throw new ApiError(0, 'unreachable', String(error));
  }
  const data = await response.json().catch(() => null);
  check();
  if (response.ok && data) return data as Preview;
  throw new ApiError(response.status, data?.detail?.code ?? data?.code ?? (data ? `http_${response.status}` : 'unreachable'), '');
}
