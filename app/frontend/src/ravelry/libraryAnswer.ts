/** ST-169: the PDFs of a member's own Ravelry library, as this app accepts them (Library.tsx shows them), and what an
 * import of one of them answers. Asked only through the member's own connection (app/backend/app/ravelry/library.py).
 * Nothing here reaches the network or the page, so it is tested on its own (library.test.mjs). */
import { connectionOf, coverOf, type Cover } from './discovery.ts';

/** Whether the member allowed PDF downloads: yes, to allow again, or not (also in an administrator's preview). */
export type PdfState = 'allowed' | 'renew' | 'none';

export interface Volume {
  id: number;
  name: string;
  /** The designer, as Ravelry credits them. */
  credit: string;
  /** The Ravelry pattern it is of, or null. */
  pattern_id: number | null;
  /** Whether Ravelry says it has files to download; null when it does not say. */
  files: boolean | null;
  cover?: Cover;
  /** The page of the library it was listed on, which the server reads again before its files (set in this browser). */
  page?: number;
}

export interface Library {
  enabled: boolean; items: Volume[]; page?: number; pages?: number; total?: number; unavailable: string; pdf: PdfState;
  retryAfter?: number;
  /** Which connection a page came through (connectionOf). */
  connection?: string;
}
export const NO_LIBRARY: Library = { enabled: false, items: [], unavailable: '', pdf: 'none' };

export interface Attachment {
  id: number; name: string; bytes: number | null; pdf: boolean; language: string; importable: boolean;
}
export interface Files { volume: { id: number; name: string; credit: string; attachments: Attachment[] }; pdf: PdfState }

/** What one import answers: under way, waiting for the member's review (or already in My Library), or ended. */
export interface Imported { op_id: string; status: 'downloading' | 'staged' | 'already' | 'failed' | 'cancelled' | 'released'; recipe_id?: string; code?: string }

const text = (value: unknown): string => (typeof value === 'string' ? value : '');
const whole = (value: unknown): value is number => typeof value === 'number' && Number.isSafeInteger(value) && value > 0;
const pdfOf = (value: unknown): PdfState => (value === 'allowed' || value === 'renew' ? value : 'none');

/** One page of the library as the server said it; an entry or an answer of another shape shows nothing. */
export function libraryAnswered(answer: Partial<Library> | null | undefined): Library {
  const seen = new Set<number>();
  const items = (Array.isArray(answer?.items) ? answer.items : []).filter(item => {
    if (!item || !whole(item.id) || seen.has(item.id) || typeof item.name !== 'string' || !item.name) return false;
    seen.add(item.id);
    return true;
  }).map(item => ({
    id: item.id, name: item.name, credit: text(item.credit), pattern_id: whole(item.pattern_id) ? item.pattern_id : null,
    files: typeof item.files === 'boolean' ? item.files : null,
    ...(() => { const cover = coverOf(item.cover); return cover && cover.from === 'library' ? { cover } : {}; })(),
  }));
  const retry = Number((answer as { retry_after?: unknown } | null | undefined)?.retry_after);
  return { enabled: Boolean(answer?.enabled), items, page: Number(answer?.page) || 1, pages: Number(answer?.pages) || 0,
    total: Number(answer?.total) || 0, unavailable: text(answer?.unavailable), pdf: pdfOf(answer?.pdf),
    ...(connectionOf(answer?.connection) ? { connection: connectionOf(answer?.connection) } : {}),
    ...(retry > 0 ? { retryAfter: retry } : {}) };
}

/** A volume's files as the server said them, or null for an answer of another shape. */
export function filesAnswered(answer: unknown, volumeId: number): Files | null {
  const found = answer as { volume?: { id?: unknown; name?: unknown; credit?: unknown; attachments?: unknown }; pdf?: unknown } | null;
  const volume = found?.volume;
  if (!volume || volume.id !== volumeId || !Array.isArray(volume.attachments)) return null;
  const seen = new Set<number>();
  const attachments = (volume.attachments as Partial<Attachment>[]).filter(item => {
    if (!item || !whole(item.id) || seen.has(item.id)) return false;
    seen.add(item.id);
    return true;
  }).map(item => ({ id: item.id as number, name: text(item.name) || 'pattern.pdf', bytes: whole(item.bytes) ? item.bytes : null,
    pdf: item.pdf === true, language: text(item.language), importable: item.importable === true }));
  return { volume: { id: volumeId, name: text(volume.name), credit: text(volume.credit), attachments }, pdf: pdfOf(found?.pdf) };
}

const STATES = new Set(['downloading', 'staged', 'already', 'failed', 'cancelled', 'released']);
/** An import's answer, or null for one of another shape. */
export function importAnswered(answer: unknown): Imported | null {
  const found = answer as Partial<Imported> | null;
  if (!found || typeof found.op_id !== 'string' || !STATES.has(found.status as string)) return null;
  return { op_id: found.op_id, status: found.status as Imported['status'],
    ...(typeof found.recipe_id === 'string' && found.recipe_id ? { recipe_id: found.recipe_id } : {}),
    ...(typeof found.code === 'string' && found.code ? { code: found.code } : {}) };
}

/** A fresh name for one import, made on this device: the same name asked again is the same import, never a second
 * download (library.py start). 8 to 64 of A-Z, a-z, 0-9, _ and -. */
export function newImport(random: (bytes: Uint8Array) => Uint8Array = bytes => crypto.getRandomValues(bytes)): string {
  return 'lib-' + Array.from(random(new Uint8Array(12)), byte => byte.toString(16).padStart(2, '0')).join('');
}

/** Words for why an import did not go on (the key in the translations), from the code the server sent. */
export function importProblem(code: string): string {
  const key: Record<string, string> = {
    ravelry_pdf_needed: 'ravelryPdfNeeded',
    ravelry_pdf_reconnect: 'ravelryPdfRenewNeeded',
    ravelry_reconnect: 'ravelryReconnectNeeded',
    ravelry_not_connected: 'ravelryNotConnectedYet',
    ravelry_connection_changed: 'ravelryConnectionChanged',
    ravelry_other_account: 'ravelryPdfOtherAccount',
    ravelry_library_item_moved: 'ravelryLibraryMoved',
    ravelry_file_missing: 'ravelryLibraryMoved',
    ravelry_file_unsupported: 'ravelryFileUnsupported',
    ravelry_download_refused: 'ravelryDownloadRefused',
    ravelry_download_too_large: 'ravelryDownloadTooLarge',
    ravelry_download_invalid: 'ravelryDownloadInvalid',
    ravelry_download_host_unreviewed: 'ravelryDownloadHostUnreviewed',
    ravelry_import_cancelled: 'ravelryImportCancelled',
    ravelry_import_interrupted: 'ravelryImportInterrupted',
    ravelry_import_running: 'ravelryImportRunning',
    ravelry_import_changed: 'ravelryImportRunning',
    ravelry_busy: 'ravelryImportBusy',
    ravelry_rate_limited: 'ravelryWait',
    preview_read_only: 'ravelryPreviewReadOnly',
  };
  return (Object.hasOwn(key, code) && key[code]) || 'ravelryImportFailed';
}

/** Whether trying the same import again could go on: a refusal that holds for this file does not. */
export const importAgain = (code: string): boolean =>
  !['ravelry_file_unsupported', 'ravelry_download_too_large', 'ravelry_download_invalid', 'ravelry_download_host_unreviewed',
    'ravelry_pdf_needed', 'ravelry_pdf_reconnect', 'ravelry_reconnect', 'ravelry_not_connected', 'preview_read_only'].includes(code);

/** A file's size in the reader's language (kB below a megabyte), or '' when Ravelry did not say. */
export function sizeOf(bytes: number | null, language: string): string {
  if (!bytes) return '';
  const mega = bytes >= 1_000_000;
  try {
    return new Intl.NumberFormat(language, { style: 'unit', unit: mega ? 'megabyte' : 'kilobyte', maximumFractionDigits: mega ? 1 : 0 })
      .format(mega ? bytes / 1_000_000 : Math.max(1, Math.round(bytes / 1000)));
  } catch { return ''; }
}
