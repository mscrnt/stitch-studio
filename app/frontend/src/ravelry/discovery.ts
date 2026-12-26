/** The Ravelry pattern metadata that Home and Community may show beside native Stitch Studio content, and how it
 * takes its place among them.
 *
 * Names, designers, the day Ravelry says a pattern was published, and a link that opens on Ravelry: no notes and
 * nothing of any Ravelry member. ST-167: for a member with their own Ravelry connection only, a card may also have one
 * cover (`cover`), which this server shows from that connection (covers.ts); never its address. The server builds one bounded list for the whole installation from a few
 * seeded searches of its own, so a page asks for it once and everybody is shown the same. */

/** ST-167: a card's one cover, for a member with their own Ravelry connection: which photo, whose it is, its shape,
 * and the list it came with (`from`, `page`), which is where this server looks for it again. Never an address. */
export interface Cover {
  id: number; credit: string; ratio: number | null; from: 'crochet' | 'knitting' | 'favorites' | 'friends' | 'library'; page: number;
  /** Which loading of its list it came with (listed): a picture of one list is never shown for another, such as after
   * connecting another Ravelry account. Set in this browser, never by the server. */
  list?: number;
  /** ST-167: and the connection that list came through (connectionOf). */
  via?: string;
}
let lists = 0;
/** A new loading of a list: its covers are its own. */
export const newList = () => ++lists;
/** The covers of these entries, marked as belonging to `list`, which came through the connection `via`. */
export function listed<T extends { cover?: Cover }>(entries: T[], list: number, via?: string): T[] {
  return entries.map(entry => (entry.cover ? { ...entry, cover: { ...entry.cover, list, ...(via ? { via } : {}) } } : entry));
}
const SOURCES = new Set(['crochet', 'knitting', 'favorites', 'friends', 'library']);   // ST-169: the member's own library too
/** A cover as this app accepts it, or undefined: anything of another shape shows no picture. */
export function coverOf(value: unknown): Cover | undefined {
  const found = value as Partial<Cover> | null | undefined;
  if (!found || !Number.isSafeInteger(found.id) || (found.id as number) < 1 || !SOURCES.has(found.from as string)
      || !Number.isInteger(found.page) || (found.page as number) < 1 || (found.page as number) > 1000) return undefined;
  const ratio = typeof found.ratio === 'number' && Number.isFinite(found.ratio) && found.ratio > 0 ? Math.min(1.91, Math.max(0.8, found.ratio)) : null;
  return { id: found.id as number, credit: typeof found.credit === 'string' ? found.credit : '', ratio, from: found.from as Cover['from'], page: found.page as number };
}
/** Where this server gives a card's cover (service.cover). */
export const coverPath = (cover: Cover, item: number) => `/integrations/ravelry/covers/${cover.from}/${cover.page}/${item}/${cover.id}`;

export interface Found {
  /** ST-167: only with the member's own connection. */
  cover?: Cover;
  id: number;
  name: string;
  /** The designer, as Ravelry credits them. */
  credit: string;
  url: string;
  free: boolean | null;
  /** 'crochet', 'knitting', or nothing when Ravelry does not say. */
  craft: string;
  /** The day Ravelry publishes as the pattern's own (YYYY-MM-DD), or null. Never the moment anything was fetched. */
  published: string | null;
  /** The price it is listed at on Ravelry ("5.00") and its currency ("USD"), or null when that is not known (ST-158).
   * An older answer has neither. A missing price never means free: only `free` says that. */
  price?: string | null;
  currency?: string | null;
  /** ST-164: how many people favour it on Ravelry, as Ravelry counts them, or null when that is not known. Ravelry's
   * favourites, never this app's likes. */
  favorites?: number | null;
}
export interface Discovery {
  enabled: boolean;
  items: Found[];
  /** Why Ravelry has nothing to say right now, if so. The page carries on with its own either way. */
  unavailable: string;
  /** Still asked, not answered yet: the page says that more is on its way (ST-157). Never part of an answer. */
  loading?: boolean;
  /** ST-167: the cursor of the next page, null at the end. Absent from an answer in which nothing came: that page is to
   * be asked again. */
  next?: string | null;
  /** Seconds Ravelry asked for a break, with ravelry_rate_limited. */
  retryAfter?: number;
  /** ST-167: which connection a page came through (connectionOf), with a page that came. */
  connection?: string;
}
export const NOTHING: Discovery = { enabled: false, items: [], unavailable: '' };

/** An entry of a list shown newest first: `at` is a day or a moment, `key` keeps two of the same apart. */
export interface Dated { at: string; key: string }

/** Newest first. Days and moments are compared as they are written, so a pattern published on a day stands under
 * what was posted that day and over everything older. */
export const newestFirst = <T extends Dated>(entries: T[]): T[] =>
  [...entries].sort((a, b) => b.at.localeCompare(a.at) || b.key.localeCompare(a.key));

/** ST-164: of the patterns shown, the ones Ravelry says most people favour, most first. Only a known count takes part:
 * an unknown one is not zero. This ranks what is here, never all of Ravelry. */
export function mostFavourited(items: Found[], most = 5): Found[] {
  return items.filter(item => Number.isInteger(item.favorites) && (item.favorites as number) >= 0)
    .sort((a, b) => (b.favorites as number) - (a.favorites as number) || a.id - b.id).slice(0, most);
}

/** Patterns with a genuine publication day: these take their place in a dated list. */
export const dated = (items: Found[]): Found[] => items.filter(item => Boolean(item.published));
/** Patterns without one. They are suggestions, and are never shown as dated activity. */
export const undated = (items: Found[]): Found[] => items.filter(item => !item.published);

/** The day as it is read where somebody is, from its own parts: a day is a day, in every time zone. */
export function day(value: string, language: string): string {
  const parts = value.split('-').map(Number);
  try { return new Intl.DateTimeFormat(language, { dateStyle: 'medium' }).format(new Date(parts[0] ?? NaN, (parts[1] ?? 1) - 1, parts[2] ?? 1)); }
  catch { return value; }
}

/** ST-167: the source a page came through, as the server names it (service.source_of): the read-only app under its
 * settings, or a digest of the member's own connection. */
export const connectionOf = (value: unknown): string | undefined =>
  (typeof value === 'string' && /^(app|account):[0-9a-f]{20}$/.test(value) ? value : undefined);
/** ST-198: whether a list came through the read-only app, which is given no pictures, rather than the member's own
 * connection. */
export const throughApp = (found: { connection?: string }): boolean => connectionOf(found.connection)?.startsWith('app:') === true;
/** ST-167: whether a later page is known to come through another source than the list it would be added to (a
 * disconnect and a new connection in another tab between two pages, or new settings of the read-only app), also when
 * it met trouble of the moment: that trouble is the new source's, so nothing of the old list is kept and the list starts
 * again from its first page, once. A source that is not known on either side is no change. */
export const otherConnection = (list: string | undefined, later: { connection?: string }): boolean =>
  Boolean(list && later.connection && list !== later.connection);

/** What the server said, as this app uses it: an answer of another shape shows nothing. */
export const answered = (answer: Partial<Discovery> | null | undefined): Discovery => {
  const items = Array.isArray(answer?.items) ? answer.items.filter(item => item && typeof item.id === 'number' && typeof item.url === 'string')
    .map(item => { const { cover, ...rest } = item; const shown = coverOf(cover); return shown ? { ...rest, cover: shown } : rest; }) : [];
  const wait = Number((answer as { retry_after?: unknown } | null | undefined)?.retry_after);
  return {
    enabled: Boolean(answer?.enabled), items, unavailable: typeof answer?.unavailable === 'string' ? answer.unavailable : '',
    ...(answer && 'next' in answer ? { next: typeof answer.next === 'string' && /^[0-9]{1,4}\.[0-9]{1,4}$/.test(answer.next) ? answer.next : null } : {}),
    ...(wait > 0 ? { retryAfter: wait } : {}),
    ...(connectionOf(answer?.connection) ? { connection: connectionOf(answer?.connection) } : {}),
  };
};

/** Codes no remote card outlives: the connection has to be made again, or it is not the one it was. */
const ENDS = new Set(['ravelry_reconnect', 'ravelry_connection_changed']);
/** ST-167: what the list shows after asking for the page after `after` (undefined: the first page), and whether that
 * page is to be asked again. As friendsPaged (friendsAnswer.ts): an answer that says Ravelry is off, or a connection to
 * make again or that changed, keeps nothing of the old list; a page in which nothing came keeps the cards and the
 * cursor; a valid page, also one that held nothing to show, goes on, without a card twice. */
export function discoveryPaged(now: Discovery, answer: Discovery, after?: string): { found: Discovery; again: boolean; restart?: boolean } {
  if (!after || !answer.enabled || ENDS.has(answer.unavailable)) return { found: answer, again: false };
  // Before trouble keeps anything: a page of another source clears the list, which starts again.
  if (otherConnection(now.connection, answer)) return { found: { ...NOTHING, enabled: true }, again: false, restart: true };
  if (!('next' in answer)) return { found: { ...now, retryAfter: answer.retryAfter }, again: true };
  const known = new Set(now.items.map(item => item.id));
  return { found: { ...answer, items: [...now.items, ...answer.items.filter(item => !known.has(item.id))] }, again: false };
}

/** ST-158: what one may narrow Home and Community to. Only a craft that is known counts: posts, shares and anything
 * whose craft nobody stated are unknown, and are shown only under All. */
export type Craft = 'knitting' | 'crochet';
export const CRAFTS: readonly Craft[] = ['knitting', 'crochet'];
export const craftOf = (value: unknown): Craft | '' => (value === 'knitting' || value === 'crochet' ? value : '');

/** One choice for every list of a page: a craft (or '' for All), the words of a search, and whether something else is
 * chosen that a Ravelry pattern cannot be known to match (Community's language, difficulty or terminology). */
export interface Narrowing { craft: Craft | ''; words?: string; unknownToRavelry?: boolean }
const fold = (text: string) => text.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();

/** Whether an entry of a known (or unknown: '') craft stays under a chosen one. */
export const keepsCraft = (craft: unknown, chosen: Craft | ''): boolean => !chosen || craftOf(craft) === chosen;

/** The Ravelry patterns that stay under a narrowing, in the order they came. Nothing is asked again for this. */
export function narrowed(items: Found[], by: Narrowing): Found[] {
  if (by.unknownToRavelry) return [];
  const words = fold(by.words ?? '').split(/\s+/).filter(Boolean);
  return items.filter(item => keepsCraft(item.craft, by.craft)
    && words.every(word => fold(`${item.name} ${item.credit}`).includes(word)));
}

const PRICE = /^[0-9]{1,7}\.[0-9]{2}$/;
const CURRENCY = /^[A-Z]{3}$/;
/** The currencies this browser can name, where it says; a well-formed code it does not know is no price. */
const KNOWN: Set<string> | null = (() => {
  try { return typeof Intl.supportedValuesOf === 'function' ? new Set(Intl.supportedValuesOf('currency')) : null; } catch { return null; }
})();
/** The price a pattern is listed at, as people read money where they are, or '' when it is not known for certain.
 * Never for a free pattern, never converted, and nothing of an answer of another shape. */
export function listedPrice(item: Pick<Found, 'free' | 'price' | 'currency'>, language: string): string {
  if (item.free === true || typeof item.price !== 'string' || typeof item.currency !== 'string'
      || !PRICE.test(item.price) || !CURRENCY.test(item.currency) || (KNOWN && !KNOWN.has(item.currency)) || !(Number(item.price) > 0)) return '';
  try { return new Intl.NumberFormat(language, { style: 'currency', currency: item.currency }).format(Number(item.price)); }
  catch { return ''; }
}
