/** ST-165: one Ravelry pattern's details as this app accepts them (app/backend/app/ravelry/client.py facts and
 * description). Anything of another shape is left out; a pattern that is not the one asked for is no answer at all. */

export interface PatternDetails {
  id: number; name: string; url: string; credit: string;
  craft: '' | 'crochet' | 'knitting'; published: string | null; free: boolean | null; price: string | null; currency: string | null;
  weight: string; gauge: string; row_gauge: string; gauge_divisor: 1 | 2 | 4 | null; gauge_pattern: string;
  yardage: number | null; yardage_max: number | null; sizes: string; favorites: number | null;
  /** Only for a member who asked with their own Ravelry connection: paragraphs of plain text. */
  description: string[];
  /** Only for a member who asked with their own Ravelry connection: up to six photos, by number, with the credit
   * Ravelry gives each. The server keeps their addresses; the browser asks it for photo N of this pattern. */
  photos: { id: number; credit: string }[];
}
export interface PatternAnswer { pattern: PatternDetails; source: 'account' | 'app' }

const words = (value: unknown, most = 300) => (typeof value === 'string' ? value.slice(0, most) : '');
const count = (value: unknown) => (typeof value === 'number' && Number.isInteger(value) && value >= 0 && value <= 2 ** 53 - 1 ? value : null);

export function patternAnswered(answer: unknown, asked: number): PatternAnswer | null {
  const found = (answer as { pattern?: Record<string, unknown> } | null)?.pattern;
  if (!found || typeof found !== 'object' || found.id !== asked) return null;
  const url = words(found.url, 400);
  if (!url.startsWith('https://www.ravelry.com/patterns/library/')) return null;
  const divisor = found.gauge_divisor;
  const day = words(found.published, 10);
  const source = (answer as { source?: unknown }).source === 'account' ? 'account' : 'app';
  const photos: { id: number; credit: string }[] = [];
  for (const one of source === 'account' && Array.isArray(found.photos) ? found.photos.slice(0, 60) : []) {
    const id = (one as { id?: unknown } | null)?.id;
    if (photos.length >= 6 || typeof id !== 'number' || !Number.isInteger(id) || id < 1 || id > 2 ** 53 - 1 || photos.some(known => known.id === id)) continue;
    photos.push({ id, credit: words((one as { credit?: unknown }).credit, 200) });
  }
  return {
    source,
    pattern: {
      id: asked, name: words(found.name) || String(asked), url, credit: words(found.credit, 200),
      craft: found.craft === 'crochet' || found.craft === 'knitting' ? found.craft : '',
      published: /^\d{4}-\d{2}-\d{2}$/.test(day) ? day : null,
      free: typeof found.free === 'boolean' ? found.free : null,
      price: typeof found.price === 'string' && /^\d{1,7}(\.\d{1,2})?$/.test(found.price) ? found.price : null,
      currency: typeof found.currency === 'string' && /^[A-Z]{3}$/.test(found.currency) ? found.currency : null,
      weight: words(found.weight, 100), gauge: words(found.gauge, 40), row_gauge: words(found.row_gauge, 40),
      gauge_divisor: divisor === 1 || divisor === 2 || divisor === 4 ? divisor : null,
      gauge_pattern: words(found.gauge_pattern, 200),
      yardage: count(found.yardage), yardage_max: count(found.yardage_max), sizes: words(found.sizes, 200),
      favorites: count(found.favorites),
      description: Array.isArray(found.description)
        ? found.description.filter((part): part is string => typeof part === 'string' && part.trim() !== '').slice(0, 60).map(part => part.slice(0, 6000))
        : [],
      photos,
    },
  };
}
