/**
 * ST-181: a link to one Community pattern, to share. It is a real path, /community/patterns/<id>, because the sites a
 * link is pasted on (Facebook, Discord) never send the part after #, and the server answers that path with what a
 * guest may see of the pattern (backend access/previews.py). Opened here, the path becomes #community/<id> at once, and
 * the page for guests or the Community page opens the pattern, as #post/<id> opens a post.
 */
const PATH = '/community/patterns/';
const HASH = '#community/';

/** The whole address to copy. A pattern's id keeps its slashes; each part is encoded on its own. */
export const patternLink = (id: string, origin = window.location.origin): string =>
  origin + PATH + id.split('/').map(encodeURIComponent).join('/');

/** The pattern the address asks for, or ''. */
export function patternWanted(hash: string): string {
  if (!hash.startsWith(HASH)) return '';
  try { return decodeURIComponent(hash.slice(HASH.length)); } catch { return ''; }
}

export const patternHash = (id: string): string => HASH + encodeURIComponent(id);

/** At the start: a shared link's path becomes the address the app reads, before anything looks at it. */
export function takePatternPath(): void {
  const { pathname } = window.location;
  if (!pathname.startsWith(PATH)) return;
  let id = '';
  try { id = pathname.slice(PATH.length).split('/').map(decodeURIComponent).join('/'); } catch { id = ''; }
  window.history.replaceState(window.history.state, '', '/' + (id ? patternHash(id) : ''));
}

/** The address without the pattern, once it was opened, so that a reload does not open it again. */
export function forgetPattern(rest = ''): void {
  if (patternWanted(window.location.hash)) window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search + rest);
}
