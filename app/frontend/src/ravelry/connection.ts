/**
 * A member's own Ravelry account (ST-152): the words for each step, and for the answer that comes back from Ravelry
 * (returned.ts). Nothing here reaches the network, the page or the translations, so it is tested on its own
 * (connection.test.mjs).
 */

export interface Connection {
  available: boolean; connected: boolean; reconnect: boolean;
  ravelry_username: string; connected_at: string; read_only: boolean;
  /** ST-169: the separate permission to download PDFs of one's own library. An older server does not say. */
  pdf?: { connected: boolean; reconnect: boolean };
}

export interface Accounts {
  version: number; client_id: string; secret_set: boolean; secret_readable: boolean; origin: string;
  callback: string; suggested_origin: string; ready: boolean; connected_members: number;
}

const OUTCOMES: Record<string, string> = {
  connected: 'ravelryOutcomeConnected',
  pdf_allowed: 'ravelryOutcomePdfAllowed',   // ST-169
  pdf_not_granted: 'ravelryOutcomePdfNotGranted',
  other_account: 'ravelryOutcomeOtherAccount',
  cancelled: 'ravelryOutcomeCancelled',
  expired: 'ravelryOutcomeExpired',
  other_session: 'ravelryOutcomeOtherSession',
  setup_changed: 'ravelryOutcomeSetupChanged',
  failed: 'ravelryOutcomeFailed',
  unavailable: 'ravelryOutcomeUnavailable',
};

/** The words for what happened on Ravelry, or '' for a word this version does not send. */
export const outcomeKey = (outcome: string): string => (Object.hasOwn(OUTCOMES, outcome) && OUTCOMES[outcome]) || '';

/** Whether the member reads it as done, or as something to try again. */
export const outcomeGood = (outcome: string): boolean => outcome === 'connected' || outcome === 'pdf_allowed';

/** Which words a failed step with the member's connection or the operator's setup is told in, and how long Ravelry
 * asked to wait (seconds, 0 when it did not say). Upstream text is never shown: errors.ts turns this into words. */
export function problemOf(error: unknown): { key: string; wait: number } {
  const known = typeof error === 'object' && error !== null ? error as { code?: unknown; detail?: { retry_after?: unknown } } : {};
  const code = typeof known.code === 'string' ? known.code : '';   // an ApiError; anything else reads as unreachable
  if (code === 'ravelry_rate_limited') {
    const wait = Number(known.detail?.retry_after);
    return { key: 'ravelryWait', wait: Number.isFinite(wait) && wait > 0 ? wait : 0 };
  }
  const key: Record<string, string> = {
    ravelry_needs_browser: 'ravelryNeedsBrowser',
    ravelry_setup_missing: 'ravelryAccountsMissing',
    ravelry_reconnect: 'ravelryReconnectNeeded',
    ravelry_not_connected: 'ravelryNotConnectedYet',
    ravelry_pdf_needed: 'ravelryPdfNeeded',
    ravelry_pdf_reconnect: 'ravelryPdfRenewNeeded',
    ravelry_connection_changed: 'ravelryConnectionChanged',
    ravelry_setup_changed: 'ravelryAccountsChanged',
    ravelry_setup_invalid: 'ravelryAccountsInvalid',
    ravelry_origin_invalid: 'ravelryOriginInvalid',
    ravelry_origin_needs_https: 'ravelryOriginNeedsHttps',
    ravelry_storage_failed: 'ravelrySecretStorageFailed',
    ravelry_response_invalid: 'ravelryResponseInvalid',
    preview_read_only: 'ravelryPreviewReadOnly',
  };
  return { key: (Object.hasOwn(key, code) && key[code]) || 'ravelryUnavailable', wait: 0 };
}

/** Saving these may replace the client, and then every member connects again. Only the server can tell whether a
 * secret typed again is the saved one, so a typed secret always counts. */
export function replacesClient(saved: Accounts, client: string, secret: string, origin: string): boolean {
  return client.trim() !== saved.client_id || origin.trim().replace(/\/+$/, '').toLowerCase() !== saved.origin.toLowerCase() || !!secret;
}
