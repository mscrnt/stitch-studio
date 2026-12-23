/** ST-164: the Ravelry friends' activity as this app accepts it (Friends.tsx shows it). */
import { connectionOf, coverOf, otherConnection, type Cover } from './discovery.ts';
export const KINDS = ['added_project_photo', 'added_stash_photo', 'queued_pattern', 'added_favorite', 'added_handspun_photo'] as const;
export interface Activity {
  id: number; kind: typeof KINDS[number]; at: string; title: string;
  friend: { id: number | null; username: string; url: string };
  /** ST-167: the activity's own photo, for the member's own connection. */
  cover?: Cover;
}
export interface Friends {
  enabled: boolean; activities: Activity[]; page?: number; pages?: number; unavailable: string; loading?: boolean;
  /** Seconds Ravelry asked for a break, with ravelry_rate_limited. */
  retryAfter?: number;
  /** ST-167: which connection a page came through (connectionOf). */
  connection?: string;
}
/** What the server said, as this app uses it: anything of another shape shows nothing. */
export function friendsAnswered(answer: Partial<Friends> | null | undefined): Friends {
  const activities = Array.isArray(answer?.activities) ? answer.activities.filter(item => item && typeof item.id === 'number'
    && (KINDS as readonly string[]).includes(item.kind) && typeof item.at === 'string' && typeof item.friend?.username === 'string'
    && typeof item.friend?.url === 'string' && item.friend.url.startsWith('https://www.ravelry.com/people/'))
    .map(item => { const { cover, ...rest } = item; const shown = coverOf(cover); return shown && shown.from === 'friends' ? { ...rest, cover: shown } : rest; }) : [];
  return { enabled: Boolean(answer?.enabled), activities, page: Number(answer?.page) || 1, pages: Number(answer?.pages) || 0,
    unavailable: typeof answer?.unavailable === 'string' ? answer.unavailable : '',
    ...(connectionOf(answer?.connection) ? { connection: connectionOf(answer?.connection) } : {}),
    ...(Number((answer as { retry_after?: unknown } | null | undefined)?.retry_after) > 0
      ? { retryAfter: Number((answer as { retry_after?: unknown }).retry_after) } : {}) };
}
/** Codes that are not trouble of the moment: the connection has to be made again, or it is not the one it was. */
const ENDS = new Set(['ravelry_reconnect', 'ravelry_connection_changed']);
/** ST-165: what Following shows after asking for `page`, and whether that page is to be asked again.
 * A later page that met trouble of the moment keeps the cards and the cursor, so the same page is asked again. A
 * connection that has to be made again, or changed, ends the list and keeps nothing of it: the cards came through a
 * connection that is no longer the one in use, and so does an answer that says there is no connection at all. */
export function friendsPaged(now: Friends, answer: Friends, page: number): { found: Friends; again: boolean; restart?: boolean } {
  // ST-167: an authoritative "not connected" (enabled false: disconnected meanwhile) keeps nothing of the old list either.
  if (page <= 1 || !answer.enabled || ENDS.has(answer.unavailable)) return { found: answer, again: false };
  // ST-167: a page of another source, also one that met trouble, keeps nothing of this list: it starts again.
  if (otherConnection(now.connection, answer)) return { found: { enabled: true, activities: [], unavailable: '' }, again: false, restart: true };
  if (!answer.unavailable) {
    return { found: { ...answer, activities: [...now.activities, ...answer.activities.filter(item => !now.activities.some(known => known.id === item.id))] }, again: false };
  }
  if (ENDS.has(answer.unavailable)) return { found: answer, again: false };
  return { found: now, again: true };
}
/** Whether that page is to be asked again: it depends on the answer alone (friendsPaged). */
export const friendsAgain = (answer: Friends, page: number) => friendsPaged({ ...answer, activities: [] }, answer, page).again;
/** Whether Ravelry has another page, also after a page that held nothing this app can show (ST-164 R2). */
export function friendsHaveMore(found: Pick<Friends, 'page' | 'pages'>): boolean {
  return (found.page ?? 1) < (found.pages ?? 0);
}
