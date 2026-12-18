/**
 * Places in a pinned text (ADR-026). A text place is the index of one part of the text as the reader shows it (a
 * paragraph, heading, list or table) and, if somebody chose words there, those words. The words count only inside that
 * part: the same words elsewhere in the text do not make the place real. The server checks this when a place is saved
 * (app/projects/records.py, `_plain` and `_text_parts`); this device checks it again against the text it really has,
 * before it says that the place is here, jumps to it or marks it.
 */

/** Marks that Markdown shows differently, and all spacing, which the screen and the source arrange differently. */
const MARKUP = /[*_`#>|[\]()!~\\\s]+/g;

/** The words of a text for comparing: without marks and spacing, in lower case. Same as `_plain` on the server. */
export const plainWords = (text: string): string => text.replace(MARKUP, '').toLowerCase();

/**
 * Whether a place is in the parts of a text that this device has shown.
 * `undefined`: the text is still being read. `null`: this device cannot read it now.
 */
export function textPlace(anchor: { page: number; quote: string }, parts: string[] | null | undefined): 'here' | 'unavailable' | 'checking' {
  if (parts === undefined) return 'checking';
  const part = parts?.[anchor.page];
  return part !== undefined && part.includes(plainWords(anchor.quote)) ? 'here' : 'unavailable';
}
