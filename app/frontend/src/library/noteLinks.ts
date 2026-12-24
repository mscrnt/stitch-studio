/**
 * ST-161: the web links in one person's private notes on a pattern (PatternNotes), so that a stitch reference or an
 * errata page written there can be opened while reading.
 *
 * Only what the person plainly wrote as a web address counts: an explicit http:// or https:// address with a host and
 * no name or password in it. Everything else stays words: javascript:, data:, a relative path, www. without a scheme,
 * HTML or Markdown. Nothing here changes the notes: the parts put back together are exactly the text that was given,
 * every character and line break in its place. A full stop, comma or closing bracket that ends a sentence after an
 * address belongs to the sentence, not to the address.
 *
 * Nothing is fetched here or anywhere else for a link: no preview, no icon. A page opens only when the person clicks it.
 */

export type NotePart = { text: string; href?: string };

// An address starts at http:// or https:// that does not follow a letter or digit, and runs to a space, a line break,
// or a character that cannot be in a plainly written address (< > " ' `), so HTML around it is never taken in.
const ADDRESS = /(?<![\p{L}\p{N}])https?:\/\/[^\s<>"'`]+/giu;
const TRAILING = new Set(['.', ',', ';', ':', '!', '?']);
const PAIRS: Record<string, string> = { ')': '(', ']': '[', '}': '{' };

/**
 * The address without what ends the sentence around it: final punctuation, and closing brackets it never opened.
 * One pass counts the brackets, and the walk back from the end only takes away what it removes, so even a note that is
 * one address followed by tens of thousands of brackets is read in time proportional to its length.
 */
function trimmed(candidate: string): string {
  const counts: Record<string, number> = { '(': 0, ')': 0, '[': 0, ']': 0, '{': 0, '}': 0 };
  for (const ch of candidate) if (ch in counts) counts[ch] = (counts[ch] ?? 0) + 1;
  let end = candidate.length;
  while (end > 0) {
    const last = candidate.charAt(end - 1);
    const opener = PAIRS[last];
    if (TRAILING.has(last)) end -= 1;
    else if (opener && (counts[last] ?? 0) > (counts[opener] ?? 0)) { counts[last] = (counts[last] ?? 0) - 1; end -= 1; }
    else break;
  }
  return candidate.slice(0, end);
}

/** The address to open, or null when it is not a safe web address. */
export function safeHref(candidate: string): string | null {
  // An @ before the host (even with an empty name, which URL forgets) makes the address read as one site and open another.
  const authority = candidate.replace(/^[a-z]+:\/\//i, '').split(/[/?#\\]/, 1)[0] ?? '';
  if (authority.includes('@')) return null;
  let url: URL;
  try { url = new URL(candidate); } catch { return null; }
  if ((url.protocol !== 'http:' && url.protocol !== 'https:') || !url.hostname || url.username || url.password) return null;
  return url.href;
}

/** The notes as words and links, in order. Joined together, the parts' text is the notes exactly. */
export function noteParts(text: string): NotePart[] {
  const parts: NotePart[] = [];
  let at = 0;
  for (const match of text.matchAll(ADDRESS)) {
    const start = match.index ?? 0;
    const address = trimmed(match[0]);
    const href = safeHref(address);
    if (!href) continue;
    if (start > at) parts.push({ text: text.slice(at, start) });
    parts.push({ text: address, href });
    at = start + address.length;
  }
  if (at < text.length) parts.push({ text: text.slice(at) });
  return parts;
}

/** The distinct links in the notes, in the order they are first written, each with the text as typed. */
export function noteLinks(text: string): Required<NotePart>[] {
  const seen = new Set<string>();
  const links: Required<NotePart>[] = [];
  for (const part of noteParts(text)) {
    if (part.href && !seen.has(part.href)) { seen.add(part.href); links.push({ text: part.text, href: part.href }); }
  }
  return links;
}
