/** The Ravelry pattern metadata that Home and Community may show beside native Stitch Studio content, and how it
 * takes its place among them.
 *
 * Names, designers, the day Ravelry says a pattern was published, and a link that opens on Ravelry: no pictures, no
 * notes and nothing of any Ravelry member. The server builds one bounded list for the whole installation from a few
 * seeded searches of its own, so a page asks for it once and everybody is shown the same. */

export interface Found {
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

/** What the server said, as this app uses it: an answer of another shape shows nothing. */
export const answered = (answer: Partial<Discovery> | null | undefined): Discovery => ({
  enabled: Boolean(answer?.enabled),
  items: Array.isArray(answer?.items) ? answer.items.filter(item => item && typeof item.id === 'number' && typeof item.url === 'string') : [],
  unavailable: typeof answer?.unavailable === 'string' ? answer.unavailable : '',
});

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
