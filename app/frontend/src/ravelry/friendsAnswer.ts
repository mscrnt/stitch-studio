/** ST-164: the Ravelry friends' activity as this app accepts it (Friends.tsx shows it). */
export const KINDS = ['added_project_photo', 'added_stash_photo', 'queued_pattern', 'added_favorite', 'added_handspun_photo'] as const;
export interface Activity {
  id: number; kind: typeof KINDS[number]; at: string; title: string;
  friend: { id: number | null; username: string; url: string };
}
export interface Friends { enabled: boolean; activities: Activity[]; page?: number; pages?: number; unavailable: string; loading?: boolean }
/** What the server said, as this app uses it: anything of another shape shows nothing. */
export function friendsAnswered(answer: Partial<Friends> | null | undefined): Friends {
  const activities = Array.isArray(answer?.activities) ? answer.activities.filter(item => item && typeof item.id === 'number'
    && (KINDS as readonly string[]).includes(item.kind) && typeof item.at === 'string' && typeof item.friend?.username === 'string'
    && typeof item.friend?.url === 'string' && item.friend.url.startsWith('https://www.ravelry.com/people/')) : [];
  return { enabled: Boolean(answer?.enabled), activities, page: Number(answer?.page) || 1, pages: Number(answer?.pages) || 0,
    unavailable: typeof answer?.unavailable === 'string' ? answer.unavailable : '' };
}
/** Whether Ravelry has another page, also after a page that held nothing this app can show (ST-164 R2). */
export function friendsHaveMore(found: Pick<Friends, 'page' | 'pages'>): boolean {
  return (found.page ?? 1) < (found.pages ?? 0);
}
