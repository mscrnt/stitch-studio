/** The patterns a member saved as favourites on Ravelry, as a collection of My Library. Asked only through the member's
 * own Ravelry connection (app/backend/app/ravelry/service.py favorites); without one the page says where to make it.
 * Each pattern is a Ravelry card that opens its details in this page's own dialog, as on Social, with the day it was
 * saved. Nothing of it is kept: the list goes with the page. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { request } from '../projects/api.ts';
import { fill } from '../projects/text.ts';
import { isCurrent } from '../offline/visit.ts';
import { useStatus } from '../offline/Offline.tsx';
import { LibraryHeading } from '../projects/WorkshopNav.tsx';
import { useEndless } from '../social/useEndless.ts';
import type { Step } from '../social/endless.ts';
import { RavelryCard } from './Discovery.tsx';
import { listed, newList, otherConnection } from './discovery.ts';
import { OpenRavelryDetails, RavelryPatternDialog, type Opening } from './PatternDetails.tsx';
import { connectionsWanted } from './returned.ts';
import { favoritesAnswered, favoritesHaveMore, favoritesPaged, NO_FAVORITES, savedOn, type Favorites } from './favoritesAnswer.ts';
import '../social/social.css';
import './ravelry.css';
import '../library/frame.css';

/** The member's favourites, a page at a time. A later page answers whether it came, and a refusal of it reaches the
 * endless loader, so it is asked once more or waits for Try now, keeping the patterns shown so far (favoritesPaged). */
function useFavorites(ready: boolean, again: number) {
  const { visit } = useApp();
  const [found, setFound] = useState<Favorites>(NO_FAVORITES);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const turn = useRef(0);
  const list = useRef(0);
  const via = useRef<string | undefined>(undefined);   // ST-167: the connection the list's first page came through
  const load = useCallback(async (page: number): Promise<boolean> => {
    const mine = ++turn.current;
    setLoading(true);
    try {
      const came = favoritesAnswered(await request<Partial<Favorites>>('GET', `/integrations/ravelry/favorites?page=${page}`));
      if (mine !== turn.current || !isCurrent(visit)) return true;   // for an earlier look: nothing of it is used
      if (page <= 1) { list.current = newList(); via.current = came.connection; }   // ST-167: the covers of this loading are its own
      if (page > 1 && otherConnection(via.current, came)) { setFound(NO_FAVORITES); void load(1); return true; }   // nothing of either list is mixed
      const answer = { ...came, items: listed(came.items, list.current, came.connection) };
      // Whether the page is asked again depends on the answer alone, never on what is shown so far.
      if (favoritesPaged(NO_FAVORITES, answer, page).again) throw { code: answer.unavailable, detail: { retry_after: answer.retryAfter ?? 0 } };
      setFound(now => favoritesPaged(now, answer, page).found);
      setFailed(false);
      return true;
    } catch (problem) {
      if (mine !== turn.current || !isCurrent(visit)) return true;
      if (page > 1) throw problem;
      setFound(NO_FAVORITES);
      setFailed(true);
      return false;
    } finally { if (mine === turn.current) setLoading(false); }
  }, [visit]);
  useEffect(() => { setFound(NO_FAVORITES); setFailed(false); if (ready) void load(1); return () => { turn.current += 1; }; }, [ready, load, again]);
  const next = favoritesHaveMore(found) ? (found.page ?? 1) + 1 : null;
  return { found, loading, failed, next, more: next ? () => load(next) : null };
}

/** What stands where the patterns would: nothing yet, a connection to make (again), trouble, or no favourites. */
function Quiet({ found, loading, failed, onAgain }: { found: Favorites; loading: boolean; failed: boolean; onAgain: () => void }) {
  const { t, visit } = useApp();
  if (found.items.length || favoritesHaveMore(found)) return null;
  if (loading) return <p className="loading-line" role="status" data-favorites-loading>{t('ravelryLoadingMore')}</p>;
  const connect = (words: string, action: string) => (
    <div className="ravelry-reconnect" data-favorites-quiet={found.unavailable || 'none'}>
      <p className="project-hint">{t(words)}</p>
      <button type="button" className="project-button" onClick={() => connectionsWanted.set({ at: Date.now(), visit })}>{t(action)}</button>
    </div>
  );
  if (found.unavailable === 'ravelry_reconnect') return connect('ravelryReconnectNeeded', 'ravelryReconnect');
  if (failed) return <div className="ravelry-reconnect" data-favorites-quiet="failed">
    <p className="project-hint">{t('ravelrySavedFailed')}</p>
    <button type="button" className="project-button" onClick={onAgain}><RefreshCw size={16} aria-hidden="true" /> {t('saveRetryNow')}</button>
  </div>;
  if (!found.enabled) return connect('ravelrySavedConnect', 'ravelrySavedConnectAction');
  if (found.unavailable) return <div className="ravelry-reconnect" data-favorites-quiet={found.unavailable}>
    <p className="project-hint">{t('ravelrySavedFailed')}</p>
    <button type="button" className="project-button" onClick={onAgain}><RefreshCw size={16} aria-hidden="true" /> {t('saveRetryNow')}</button>
  </div>;
  return <p className="project-hint" data-favorites-quiet="none">{t('ravelrySavedNone')}</p>;
}

export default function FavoritesPage() {
  const { t, language, visit } = useApp();
  const { online } = useStatus();
  const [again, setAgain] = useState(0);
  const favorites = useFavorites(online, again);
  const { found } = favorites;
  const steps: Step[] = favorites.more && favorites.next ? [{ key: `favorites:${favorites.next}`, run: favorites.more }] : [];
  const going = useEndless(steps, `favorites:${again}:${visit.user ?? ''}:${visit.person}`);
  const [open, setOpen] = useState<Opening | null>(null);
  useEffect(() => { setOpen(null); }, [visit]);
  const busy = going.state === 'loading' || going.state === 'waiting';
  return (
    <OpenRavelryDetails.Provider value={setOpen}>
      <div className="projects-page ravelry-favorites library-frame" data-ravelry-favorites>
        <header className="projects-head">
          <div><LibraryHeading>{t('ravelrySavedTitle')}</LibraryHeading><p>{t('ravelrySavedIntro')}</p></div>
        </header>
        {!online ? <p className="project-hint" data-favorites-quiet="offline">{t('ravelrySavedOffline')}</p> : <>
          {found.total ? <p className="project-hint" data-favorites-total={found.total}>{fill(t('ravelrySavedCount'), { count: String(found.total) })}</p> : null}
          {found.items.length > 0 && <div className="ravelry-items recipe-grid grid-medium" data-favorites-list>
            {found.items.map(item => <RavelryCard key={item.id} item={item}
              saved={item.saved ? fill(t('ravelrySavedOn'), { date: savedOn(item.saved, language) }) : ''} />)}
          </div>}
          <Quiet found={found} loading={favorites.loading} failed={favorites.failed} onAgain={() => setAgain(value => value + 1)} />
          {/* ST-166: also after pages that held nothing to show, while Ravelry has more: the next page stays reachable. */}
          {(found.items.length > 0 || steps.length > 0) && <div className="social-end" data-feed-end={steps.length ? going.state : 'end'}>
            <div ref={going.end} className="social-end-watch" aria-hidden="true" />
            <p className="project-hint social-end-note" role="status" aria-live="polite">
              {busy ? t('socialMoreLoading') : going.state === 'failed' ? t('socialMoreFailed') : !steps.length && found.items.length ? t('ravelrySavedEnd') : ''}</p>
            {steps.length > 0 && !busy && <button type="button" className="project-button" onClick={going.ask} data-more>
              {t(going.state === 'failed' ? 'saveRetryNow' : 'socialMore')}</button>}
          </div>}
          {found.items.length > 0 && <p className="ravelry-note project-hint" data-ravelry-note>{t('ravelryAttribution')}</p>}
        </>}
      </div>
      {open && <RavelryPatternDialog pattern={open} onClose={() => setOpen(null)} />}
    </OpenRavelryDetails.Provider>
  );
}
