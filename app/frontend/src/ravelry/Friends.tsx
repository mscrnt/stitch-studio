/** ST-164: what one's own Ravelry friends did lately, for Following. Asked only for a member with their own Ravelry
 * connection, under the username Ravelry verified for it (app/backend/app/ravelry/service.py friends). Which friend,
 * what kind of thing, its title and when: no photos, no notes, nothing fetched from elsewhere. Ravelry keeps only
 * the last 30 days of it. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { ExternalLink, Users } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { request } from '../projects/api.ts';
import { fill } from '../projects/text.ts';
import { isCurrent } from '../offline/visit.ts';
import './ravelry.css';
import { friendsAnswered, friendsHaveMore, KINDS, type Activity, type Friends } from './friendsAnswer.ts';
export { friendsAnswered, friendsHaveMore, KINDS, type Activity, type Friends };

const NONE: Friends = { enabled: false, activities: [], unavailable: '' };

/** The member's friends' activity, a page at a time. `ready`: only while Following is shown. */
export function useFriends(ready: boolean) {
  const { visit } = useApp();
  const [found, setFound] = useState<Friends>(NONE);
  const [loading, setLoading] = useState(false);
  const turn = useRef(0);
  const load = useCallback(async (page: number) => {
    const mine = ++turn.current;
    setLoading(true);
    try {
      const answer = friendsAnswered(await request<Partial<Friends>>('GET', `/integrations/ravelry/friends?page=${page}`));
      if (mine !== turn.current || !isCurrent(visit)) return;
      setFound(now => page > 1 ? { ...answer, activities: [...now.activities, ...answer.activities.filter(item => !now.activities.some(known => known.id === item.id))] } : answer);
    } catch { if (mine === turn.current && isCurrent(visit)) setFound(now => page > 1 ? now : NONE); }
    if (mine === turn.current) setLoading(false);
  }, [visit]);
  useEffect(() => { setFound(NONE); if (ready) void load(1); return () => { turn.current += 1; }; }, [ready, load]);
  const more = friendsHaveMore(found) ? () => void load((found.page ?? 1) + 1) : null;
  return { found: loading ? { ...found, loading } : found, more };
}

/** One thing a Ravelry friend did, marked as Ravelry's, with the way to that friend on Ravelry. */
export function FriendCard({ item }: { item: Activity }) {
  const { t, language } = useApp();
  let when = item.at;
  try { when = new Intl.DateTimeFormat(language, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(item.at)); } catch { /* as written */ }
  return (
    <article className="ravelry-item ravelry-friend" data-friend-activity={item.id} data-source="ravelry-friends" data-at={item.at}>
      <p className="ravelry-source"><Users size={14} aria-hidden="true" /> {t('ravelryFriendSource')}</p>
      <p>{fill(t(`ravelryActivity_${item.kind}`), { name: item.friend.username })}</p>
      {item.title && <h3>{item.title}</h3>}
      <p className="project-hint">{when}</p>
      <a href={item.friend.url} target="_blank" rel="noreferrer" aria-label={fill(t('ravelryFriendOpen'), { name: item.friend.username })}>
        {t('ravelryOpen')}<ExternalLink size={16} aria-hidden="true" /></a>
    </article>
  );
}

/** One quiet line when Ravelry has nothing of one's friends to show, and nothing at all without a connection. */
export function FriendsQuiet({ found }: { found: Friends }) {
  const { t } = useApp();
  if (found.loading) return <p className="loading-line" role="status" data-friends-loading>{t('ravelryLoadingMore')}</p>;
  // A page that held nothing to show, while Ravelry has more, is not "nothing": More asks for the next one.
  if (!found.enabled || found.activities.length || friendsHaveMore(found)) return null;
  return <p className="project-hint" data-friends-quiet={found.unavailable || 'none'}>
    {t(found.unavailable === 'ravelry_reconnect' ? 'ravelryReconnectNeeded' : found.unavailable ? 'ravelryFriendsQuiet' : 'ravelryFriendsNone')}</p>;
}
