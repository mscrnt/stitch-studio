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
