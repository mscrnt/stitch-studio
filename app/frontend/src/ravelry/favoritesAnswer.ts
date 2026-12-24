/** The patterns a member saved as favourites on Ravelry, as this app accepts them (Favorites.tsx shows them). Asked
 * only through the member's own connection, for the username it verified (app/backend/app/ravelry/service.py
 * favorites). Nothing here reaches the network or the page, so it is tested on its own (favorites.test.mjs). */
import { connectionOf, coverOf, otherConnection, type Found } from './discovery.ts';

export interface Saved extends Found {
  /** When the member saved it on Ravelry (ISO), or null when Ravelry does not say. Not when it was published. */
  saved: string | null;
}
export interface Favorites {
  enabled: boolean; items: Saved[]; page?: number; pages?: number; total?: number; unavailable: string; loading?: boolean;
  /** Seconds Ravelry asked for a break, with ravelry_rate_limited. */
  retryAfter?: number;
  /** ST-167: which connection a page came through (connectionOf). */
  connection?: string;
}
export const NO_FAVORITES: Favorites = { enabled: false, items: [], unavailable: '' };

const PATTERN = 'https://www.ravelry.com/patterns/library/';
const text = (value: unknown): string => (typeof value === 'string' ? value : '');

/** What the server said, as this app uses it: an entry or an answer of another shape shows nothing. */
export function favoritesAnswered(answer: Partial<Favorites> | null | undefined): Favorites {
  const seen = new Set<number>();
  const items = (Array.isArray(answer?.items) ? answer.items : []).filter(item => {
    if (!item || typeof item.id !== 'number' || !Number.isSafeInteger(item.id) || item.id < 1 || seen.has(item.id)) return false;
    if (typeof item.name !== 'string' || !item.name || typeof item.url !== 'string' || !item.url.startsWith(PATTERN)) return false;
    seen.add(item.id);
    return true;
  }).map(item => ({
    id: item.id, name: item.name, url: item.url, credit: text(item.credit), craft: text(item.craft),
    free: typeof item.free === 'boolean' ? item.free : null,
    published: typeof item.published === 'string' && item.published ? item.published : null,
    price: typeof item.price === 'string' ? item.price : null, currency: typeof item.currency === 'string' ? item.currency : null,
    saved: typeof item.saved === 'string' && item.saved && !Number.isNaN(Date.parse(item.saved)) ? item.saved : null,
    ...(() => { const cover = coverOf(item.cover); return cover && cover.from === 'favorites' ? { cover } : {}; })(),   // ST-167
  }));
  const retry = Number((answer as { retry_after?: unknown } | null | undefined)?.retry_after);
  return { enabled: Boolean(answer?.enabled), items, page: Number(answer?.page) || 1, pages: Number(answer?.pages) || 0,
    total: Number(answer?.total) || 0, unavailable: typeof answer?.unavailable === 'string' ? answer.unavailable : '',
    ...(connectionOf(answer?.connection) ? { connection: connectionOf(answer?.connection) } : {}),
    ...(retry > 0 ? { retryAfter: retry } : {}) };
}

/** Codes that are not trouble of the moment: the connection has to be made again, or it is not the one it was. */
const ENDS = new Set(['ravelry_reconnect', 'ravelry_connection_changed']);

/** What My Library shows after asking for `page`, and whether that page is to be asked again: as Following does
 * (friendsAnswer.ts). A later page that met trouble of the moment keeps the cards and the cursor; a connection that has
 * to be made again, or changed, or is not there any more, ends the list and keeps nothing that came through it. */
/** ST-169: also for a member's library PDFs (Library.tsx), a list of the same kind. */
export type Paged = Pick<Favorites, 'enabled' | 'unavailable' | 'connection'> & { items: { id: number }[] };
export function favoritesPaged<F extends Paged = Favorites>(now: F, answer: F, page: number): { found: F; again: boolean; restart?: boolean } {
  if (page <= 1) return { found: answer, again: false };
  // ST-167: a page of another source, also one that met trouble, keeps nothing of this list: it starts again.
  if (answer.enabled && !ENDS.has(answer.unavailable) && otherConnection(now.connection, answer)) {
    return { found: { enabled: true, items: [], unavailable: '' } as unknown as F, again: false, restart: true };
  }
  // ST-166 R1: "not connected" (the connection went before this request, in another tab say) is the answer itself, not
  // trouble of the moment: it replaces the list, so no card of the old connection stays and the way to connect shows.
  if (!answer.enabled) return { found: answer, again: false };
  if (!answer.unavailable) {
    return { found: { ...answer, items: [...now.items, ...answer.items.filter(item => !now.items.some(known => known.id === item.id))] }, again: false };
  }
  if (ENDS.has(answer.unavailable)) return { found: answer, again: false };
  return { found: now, again: true };
}

/** Whether Ravelry has another page, also after a page that held nothing this app can show. */
export const favoritesHaveMore = (found: Pick<Favorites, 'page' | 'pages'>): boolean => (found.page ?? 1) < (found.pages ?? 0);

/** The day a favourite was saved, in the reader's language, or '' when that is not known. */
export function savedOn(value: string | null, language: string): string {
  if (!value) return '';
  try { return new Intl.DateTimeFormat(language, { dateStyle: 'medium' }).format(new Date(value)); } catch { return ''; }
}
