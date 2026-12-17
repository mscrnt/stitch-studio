/** Outgoing mail, one's own address, and the links in messages. */
import { ask } from '../household/api.ts';
import { request } from '../projects/api.ts';

/** As long as the server waits for the mail server, and a little more. */
const SENDING = 45_000;

// ── Before the sign-in ─────────────────────────────────────────────────────

export const askToJoin = (email: string, language: string) => ask<{ state: 'mail_sent' }>('POST', '/access/enroll', { email, language }, SENDING);
export const checkJoining = (link: string) => ask<{ email: string }>('POST', '/access/enroll/check', { link });
export const finishJoining = (link: string, username: string, password: string) => ask<{ username: string }>('POST', '/access/enroll/complete', { link, username, password });
export const forgotPassword = (email: string) => ask<{ code: 'requested' | 'ask_administrator' }>('POST', '/auth/forgot-password', { email });
export const checkReset = (link: string) => ask<{ username: string }>('POST', '/auth/recovery/check', { link });
export const finishReset = (link: string, password: string) => ask<{ username: string }>('POST', '/auth/recovery/complete', { link, password });

// ── One's own address ──────────────────────────────────────────────────────

export interface OwnAddress {
  /** What stands in the account, which an administrator may have typed in. It proves nothing. */
  entered: string;
  /** Where a link for a forgotten password goes, or ''. */
  verified: string;
  waiting: { address: string; expires_at: string } | null;
  /** Whether this server can send messages now. */
  available: boolean;
}
export const ownAddress = () => request<OwnAddress>('GET', '/auth/email');
export const changeAddress = (password: string, email: string) => request<OwnAddress>('PUT', '/auth/email', { password, email }, SENDING);
/** Which address this very link is about. Asking does not use it up. */
export const checkAddress = (link: string) => request<{ email: string }>('POST', '/auth/email/check', { link });
export const confirmAddress = (link: string) => request<OwnAddress>('POST', '/auth/email/confirm', { link });

// ── For administrators ─────────────────────────────────────────────────────

export const FIELDS = ['mail_enabled', 'mail_host', 'mail_port', 'mail_username', 'mail_from', 'mail_security', 'mail_origin', 'mail_announcements_enabled'] as const;
export type MailField = typeof FIELDS[number];
export interface MailSettings extends Record<MailField, string> {
  mail_tmpl_welcome_subject: string; mail_tmpl_welcome_body: string;
  /** All that anybody hears about it. */
  mail_password_set: boolean;
  environment_managed: string[]; revision: number;
  /** Codes, or ''. The second is about messages with a link to this server in them. */
  problem: string; links_problem: string;
  last: { at: string; kind: string; problem: string } | null;
}
/** Without `mail_password` it stays as it is, and null takes it away. */
export type MailChange = Partial<Record<MailField | 'mail_tmpl_welcome_subject' | 'mail_tmpl_welcome_body', string>> & { mail_password?: string | null };
export const getMail = () => request<MailSettings>('GET', '/admin/mail');
export const changeMail = (revision: number, change: MailChange) => request<MailSettings>('PUT', '/admin/mail', { revision, ...change });
export const testMail = (to: string) => request('POST', '/admin/mail/test', { to }, SENDING);
export const testWelcome = (subject: string, text: string) => request('POST', '/admin/mail/templates/test', { subject, text }, SENDING);
