/** Guests, registration and invitations: what the server offers before the sign-in, and to administrators. */
import { ApiError, request } from '../projects/api.ts';
import { ask, type Account, type SignedIn } from '../household/api.ts';
import type { Facts, Full } from '../community/api.ts';
import type { CatalogAnswer, PageBody } from '../community/useCatalogPages.ts';

export const MODES = ['invite_only', 'approval_required', 'open'] as const;
export type Mode = typeof MODES[number];

/** All that the pages before the sign-in are told about the settings. */
export interface Access {
  registration_mode: Mode; community: boolean;
  /** Whether guests may read Public posts. */
  social: boolean;
  /** Whether somebody can make an account with a mailbox now. False in open mode: the server cannot send mail. */
  open_signup: boolean;
  /** Whether a forgotten password can be replaced with a message. */
  recovery: boolean;
}
export interface Policy { allow_guest_browsing: boolean; community_visible_to_guests: boolean; registration_mode: Mode; revision: number; effective: { community: boolean; mail: boolean } }
export interface Invitation {
  id: string; username: string; created_at: string; expires_at: string; closed_at: string | null; created_by: string; used_by: string;
  state: 'open' | 'expired' | 'used' | 'withdrawn' | 'restored';
}
export type Made = Invitation & { invitation: string };

/** What a guest sees of a pattern. Less than a member does, see app/access/public.py. */
export type PublicFacts = Omit<Facts, 'version'>;
export type PublicPattern = PublicFacts & Full;

// ── Before the sign-in ─────────────────────────────────────────────────────

/**
 * For guests. It sends no sign-in, also if this browser still has one, and nothing of it is kept: not by the browser,
 * not on this device. So a page for guests can never show what belongs to whoever used this browser before.
 */
async function look<T>(path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    // ST-167: a page of the catalog is asked with its choice in the body, never in the address. Without a sign-in no
    // CSRF token is due (the server asks one only of a request that carries the sign-in cookie).
    response = await window.fetch(`/api${path}`, { credentials: 'omit', cache: 'no-store', signal: AbortSignal.timeout(20_000),
      ...(body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }) });
  } catch { throw new ApiError(0, 'unreachable', 'No connection'); }
  const data = await response.json().catch(() => null);
  if (response.ok && data) return data as T;
  if (!data?.detail) throw new ApiError(0, 'unreachable', response.statusText);
  throw new ApiError(response.status, data.detail.code ?? `http_${response.status}`, data.detail.message ?? '');
}

const at = (id: string) => id.split('/').map(encodeURIComponent).join('/');
export const access = () => look<Access>('/access');
export const guestBrowse = () => look<{ entries: PublicFacts[] }>('/public/community').then(answer => answer.entries);
/** ST-167: one page of what guests see, narrowed by the server (access/public.py browse_page). */
export const guestPage = (body: PageBody) => look<CatalogAnswer<PublicFacts>>('/public/community/page', body);
export const guestPreview = (id: string) => look<PublicPattern>(`/public/community/entries/${at(id)}`);
/** Bytes for guests, such as a written pattern of an offered version: also without a sign-in, and nothing is kept. */
export async function guestBytes(path: string): Promise<ArrayBuffer> {
  let response: Response;
  try {
    response = await window.fetch(`/api${path}`, { credentials: 'omit', cache: 'no-store', signal: AbortSignal.timeout(60_000) });
  } catch { throw new ApiError(0, 'unreachable', 'No connection'); }
  if (response.ok) return response.arrayBuffer();
  const data = await response.json().catch(() => null);
  throw new ApiError(response.status, data?.detail?.code ?? `http_${response.status}`, data?.detail?.message ?? '');
}

export const checkInvitation = (invitation: string) => ask<{ username: string; expires_at: string }>('POST', '/access/invitation', { invitation });
/** Without a user in the answer, the request waits for an administrator. */
export const register = (wanted: { username: string; password: string; language: string; invitation?: string }) =>
  ask<Partial<SignedIn> & { state?: 'pending' }>('POST', '/access/register', wanted);

// ── For administrators ─────────────────────────────────────────────────────

export const getPolicy = () => request<Policy>('GET', '/admin/access');
export const changePolicy = ({ effective: _, ...policy }: Policy) => request<Policy>('PUT', '/admin/access', policy);
export const listInvitations = () => request<{ invitations: Invitation[]; longest_days: number }>('GET', '/admin/invitations');
export const invite = (days: number, username: string) => request<Made>('POST', '/admin/invitations', { days, ...(username ? { username } : {}) });
export const withdraw = (id: string) => request<Invitation>('DELETE', `/admin/invitations/${encodeURIComponent(id)}`);
/** `seen` is what the administrator decided about, so that nobody overrules somebody else without knowing. */
export const decide = (account: Account, decision: 'active' | 'rejected') =>
  request<Account>('PUT', `/admin/users/${encodeURIComponent(account.id)}/admission`, { decision, seen: account.admission });
