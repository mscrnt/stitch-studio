/** The timeline: posts one may see, from everybody (Feed), from the people one follows (Following) or one's own (My
 * Posts), in the order one chooses; and, apart from them, the people one follows. Online only. Nothing here reaches
 * anybody's patterns, stash or projects. ST-164: what is shared with one is in My Library > Shared now. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { PenSquare, TrendingUp } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { useStatus } from '../offline/Offline.tsx';
import { explain, joined, mine as loadMine, setState, SORTS, timeline, VIEWS, type Full, type Mine, type Person, type Post, type Sort, type View } from './api.ts';
import Composer from './Composer.tsx';
import { guestTarget } from './GuestTimeline.tsx';
import { FollowsPanel, PersonView } from './People.tsx';
import { PostCard } from './parts.tsx';
import PostView from './PostView.tsx';
import ScrollChrome from '../components/ScrollChrome.tsx';
import { RavelryCard, RavelryFrom, RavelryInFeed, useDiscovery } from '../ravelry/Discovery.tsx';
import { CRAFTS, dated, keepsCraft, newestFirst, throughApp, type Craft } from '../ravelry/discovery.ts';
import { FriendCard, FriendsQuiet, useFriends } from '../ravelry/Friends.tsx';
import Trending from './Trending.tsx';
import { FormDialog } from '../stash/parts.tsx';
import type { Step } from './endless.ts';
import { useEndless } from './useEndless.ts';
import { OpenRavelryDetails, RavelryPatternDialog, type Opening } from '../ravelry/PatternDetails.tsx';
import './social.css';

/** Whether the page is wide enough for Trending to stand beside the posts (as HomePage.css lays them out). */
function useWide(query = '(min-width: 1001px)'): boolean {
  const [wide, setWide] = useState(() => typeof window !== 'undefined' && Boolean(window.matchMedia?.(query).matches));
  useEffect(() => {
    const list = window.matchMedia?.(query);
    if (!list) return undefined;
    const changed = () => setWide(list.matches);
    list.addEventListener('change', changed);
    return () => list.removeEventListener('change', changed);
  }, [query]);
  return wide;
}

/** `postSlot`: where the page wants the way to write a post, such as Social's header beside Import pattern (ST-158). The
 * button and the composer stay this feed's own, so there is one of each. `trendingSlot`: where the page keeps Trending
 * beside the posts on a wide screen (ST-164); on a narrow one Trending folds into one line above the posts instead. */
export default function TimelinePage({ onSettings, embedded=false, postSlot=null, trendingSlot=null }: { onSettings: () => void; embedded?:boolean; onOpenRecipe?:(id:string)=>void; postSlot?:HTMLElement|null; trendingSlot?:HTMLElement|null }) {
  const { t, language, visit } = useApp();
  const { online } = useStatus();
  const [view, setView] = useState<View>('all');
  const [sort, setSort] = useState<Sort>('newest');
  const [people, setPeople] = useState(false);
  const [me, setMe] = useState<Mine | null>(null);
  const [posts, setPosts] = useState<Post[] | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const [failed, setFailed] = useState('');
  // Opened from a link: the post or person in the address, which is taken out of it at once.
  const [open, setOpen] = useState<string | null>(() => guestTarget(window.location.hash)?.post ?? null);
  const [who, setWho] = useState<Person | null>(() => { const id = guestTarget(window.location.hash)?.person; return id ? { id, username: '', name: '', avatar: null } : null; });
  useEffect(() => { if (guestTarget(window.location.hash)) window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search); }, []);
  const [writing, setWriting] = useState<{ from?: Full } | null>(null);
  const turn = useRef(0);
  const wide = useWide();

  /** ST-165: a later page (`before`) answers whether it came, and its refusal reaches endless loading, which asks once
   * more or waits for Try now: the posts shown so far stay, with no message over them. */
  const load = useCallback(async (shown: View, order: Sort, before?: string | null): Promise<boolean> => {
    const mine = ++turn.current;
    try {
      const [own, page] = await Promise.all([before ? Promise.resolve(null) : loadMine(), timeline(shown, before, order)]);
      if (mine !== turn.current) return true;   // an answer for an earlier look, or for whoever was signed in before
      if (own) setMe(own);
      setPosts(now => (before && now ? joined(now, page.posts) : page.posts));
      setNext(page.next);
      setFailed('');
      return true;
    } catch (problem) {
      if (mine !== turn.current) return true;
      if (before) throw problem;
      setFailed(explain(problem, t, 'socialLoadFailed'));
      return false;
    }
  }, [language]);
  useEffect(() => { if (online && !people) void load(view, sort); return () => { turn.current += 1; }; }, [online, view, sort, people, load]);
  useEffect(() => { if (people) loadMine().then(setMe, () => undefined); }, [people]);
  const Heading = embedded ? 'h2' : 'h1';
  // Ravelry pattern metadata, if it is set up: the Feed shows it, and Trending ranks it by Ravelry's own favourites.
  const ravelry = useDiscovery(online);
  // Following holds what one's own Ravelry friends did, when one connected one's Ravelry account.
  const friends = useFriends(online && view === 'following' && !people);
  // ST-158: the Feed narrowed to one craft, from what is already here. Only Ravelry patterns say their craft, so a post
  // (of unknown craft) is shown under All only. Nothing is asked again for this.
  const [craft, setCraft] = useState<Craft | ''>('');
  const crafts = view === 'all' && ravelry.items.some(item => item.craft) ? CRAFTS : [];
  const chosenCraft = crafts.length ? craft : '';
  const craftShown = Boolean(chosenCraft) && ravelry.items.some(item => keepsCraft(item.craft, chosenCraft));
  // ST-164: other sources stand among the posts only in date order, by the day or moment they happened. In the most
  // liked or the oldest first, they keep their own group under the posts: Ravelry's favourites are not likes here, and a
  // few of Ravelry's newest are not the oldest of anything.
  const byDate = sort === 'newest';
  const native = (chosenCraft ? [] : posts ?? []).map(post => ({ kind: 'post' as const, at: post.created_at, key: post.id, item: post }));
  const feed = byDate ? newestFirst([
    ...native,
    ...(view === 'all' ? dated(ravelry.items).filter(item => keepsCraft(item.craft, chosenCraft)).map(item => ({ kind: 'ravelry' as const, at: item.published as string, key: `ravelry:${item.id}`, item })) : []),
    ...(view === 'following' ? friends.found.activities.map(item => ({ kind: 'friend' as const, at: item.at, key: `friend:${item.id}`, item })) : []),
  ]) : native;
  // ST-165: the next pages load as the reader reaches the end (useEndless). In date order the posts and the friends'
  // activity stand among each other, so both go on together; in another order the friends keep their own group under
  // the posts, and go on once the posts have all come.
  const friendsNext = view === 'following' && !people && friends.more && friends.next && (byDate || !next) ? friends.next : null;
  const steps: Step[] = [];
  if (next && !people) { const before = next; steps.push({ key: `native:${before}`, run: () => load(view, sort, before) }); }
  if (friendsNext && friends.more) steps.push({ key: `friends:${friendsNext}`, run: friends.more });
  // ST-167: the Feed's Ravelry patterns go on as well: among the posts by their own day in date order, and in another
  // order in their own group under the posts, once the posts have all come. Never in Following or My Posts.
  const ravelryNext = view === 'all' && !people && ravelry.more && (byDate || !next) ? ravelry.next : null;
  if (ravelryNext && ravelry.more) steps.push({ key: `ravelry:${ravelryNext}`, run: ravelry.more });
  const going = useEndless(steps, `${view}:${sort}:${people}:${visit.user ?? ''}:${visit.person}`);
  const [trendingOpen, setTrendingOpen] = useState(false);
  // ST-165: a Ravelry pattern's details, in this page's own dialog. Choosing another view, order or account closes it.
  const [ravelryOpen, setRavelryOpen] = useState<Opening | null>(null);
  useEffect(() => { setRavelryOpen(null); }, [view, sort, visit]);
  const openRavelry = useCallback((pattern: Opening) => { setTrendingOpen(false); setRavelryOpen(pattern); }, []);

  const taking = Boolean(me?.profile && me.profile.state === 'on');
  const [turning, setTurning] = useState(false);
  // Only one's own choice turns a profile on: here, as in My Account.
  const turnOn = async () => {
    setTurning(true);
    try { setMe(await setState('on')); setFailed(''); } catch (problem) { setFailed(explain(problem, t)); }
    setTurning(false);
  };
  const show = (value: View) => { setView(value); setPeople(false); setPosts(null); setNext(null); };
  const order = (value: Sort) => { setSort(value); setPosts(null); setNext(null); };
  const newPost = taking && (postSlot
    ? <button type="button" className="project-button project-button--main home-post" onClick={() => setWriting({})} data-new-post
        aria-label={t('socialNewPost')}><PenSquare size={18} aria-hidden="true" /><span>{t('socialPostShort')}</span></button>
    : <button type="button" className="project-button project-button--main" onClick={() => setWriting({})} data-new-post><PenSquare size={18} /> {t('socialNewPost')}</button>);
  const trending = <Trending ravelry={ravelry} ready={online} onOpen={setOpen} onPeople={() => setPeople(true)} />;
  const busy = going.state === 'loading' || going.state === 'waiting';
  const shownSomething = feed.length > 0 || (view === 'following' && friends.found.activities.length > 0) || (view === 'all' && ravelry.items.length > 0);
  // One end of the list: watched for endless loading, saying what happens, with Show more (or Try now) for whoever does
  // not scroll. It stands where the next page comes: under the posts, or under the friends' group in another order.
  const endBlock = (
    <div className="social-end" data-feed-end={steps.length ? going.state : 'end'}>
      <div ref={going.end} className="social-end-watch" aria-hidden="true" />
      <p className="project-hint social-end-note" role="status" aria-live="polite">
        {busy ? t('socialMoreLoading') : going.state === 'failed' ? t('socialMoreFailed') : !steps.length && shownSomething && posts !== null ? t('socialEnd') : ''}</p>
      {steps.length > 0 && !busy && <button type="button" className="project-button" onClick={going.ask} data-more>
        {t(going.state === 'failed' ? 'saveRetryNow' : 'socialMore')}</button>}
    </div>
  );
  const friendsGroupLast = !byDate && view === 'following' && !next;
  // ST-167: in the Feed the end stands after everything shown: after the Suggestions (the patterns without a day) in
  // date order, and in another order under the Ravelry group once the posts have all come, since that is what goes on.
  const ravelryGroupLast = view === 'all' && posts !== null && (byDate || !next);
  const moreButton = friendsGroupLast || ravelryGroupLast ? null : endBlock;
  return (
    <OpenRavelryDetails.Provider value={openRavelry}>
    <div className={`projects-page social-page${embedded ? ' social-page--embedded' : ''}`}>
      {/* On Social the page has its own heading: the feed comes first, with one way to write a post. */}
      {embedded ? <h2 className="visually-hidden">{t('socialTitle')}</h2> : (
        <header className="projects-head">
          <div><Heading>{t('socialTitle')}</Heading><p>{t('socialIntro')}</p></div>
          {newPost}
        </header>
      )}
      {(!me?.profile || me.profile.state === 'off') && me && <p className="project-note" data-profile-off={me.profile ? '' : undefined} data-no-profile={me.profile ? undefined : ''}>
        {t(me.profile ? 'socialProfileIsOff' : 'socialProfileNone')}{' '}
        <button type="button" className="project-button" onClick={() => void turnOn()} disabled={turning || !online} data-turn-on>{t('socialTurnOn')}</button>{' '}
        <button type="button" className="project-button" onClick={onSettings}>{t('shareToSettings')}</button></p>}
      {/* One compact bar: which posts, in which order, and the way to write a post. It slides out of the way while
        * somebody reads down the feed and comes back on a small push up. */}
      <ScrollChrome className="social-chrome" label={t('socialShow')}>
        <div className="social-filter-row">
          <div className="segmented social-tabs" role="tablist" aria-label={t('socialShow')}>
            {VIEWS.map(value => (
              <button key={value} type="button" role="tab" aria-selected={!people && view === value} data-tab={value}
                onClick={() => show(value)}><span>{t(`socialView_${value}`)}</span></button>
            ))}
          </div>
          <label className="social-tab-select" data-tab-select>
            <span className="visually-hidden">{t('socialShow')}</span>
            <select value={view} onChange={event => show(event.target.value as View)}>
              {VIEWS.map(value => <option key={value} value={value}>{t(`socialView_${value}`)}</option>)}
            </select>
          </label>
          <label className="social-tab-select social-sort" data-sort-select>
            <span className="visually-hidden">{t('socialSort')}</span>
            <select value={sort} onChange={event => order(event.target.value as Sort)} aria-label={t('socialSort')}>
              {SORTS.map(value => <option key={value} value={value}>{t(`socialSort_${value}`)}</option>)}
            </select>
          </label>
          {crafts.length > 0 && (
            <label className="social-tab-select craft-select" data-craft-filter>
              <span className="visually-hidden">{t('communityCraft')}</span>
              <select value={chosenCraft} onChange={event => setCraft(event.target.value as Craft | '')}>
                <option value="">{t('communityAll')}</option>
                {crafts.map(value => <option key={value} value={value}>{t(`craft_${value}`)}</option>)}
              </select>
            </label>
          )}
          {/* ST-165: on a narrow screen Trending opens from this bar, so it adds no row above the posts. */}
          {online && !(wide && trendingSlot) && !people && (
            <button type="button" className="project-button social-trending-open" onClick={() => setTrendingOpen(true)} data-trending-open
              aria-haspopup="dialog" aria-label={t('trendingTitle')}><TrendingUp size={18} aria-hidden="true" /><span>{t('trendingTitle')}</span></button>
          )}
          {embedded && !postSlot && newPost}
        </div>
      </ScrollChrome>
      {trendingOpen && online && !(wide && trendingSlot) && (
        <FormDialog title={t('trendingTitle')} t={t} onClose={() => setTrendingOpen(false)} className="social-trending-sheet">
          <div data-trending-sheet>{trending}</div>
        </FormDialog>
      )}
      {!online && <p className="project-hint">{t('socialNeedsConnection')}</p>}
      {failed && <p className="project-error" role="alert">{failed} <button type="button" className="project-button" onClick={() => void load(view, sort)}>{t('saveRetryNow')}</button></p>}
      {people ? (online && <div className="social-people" data-people>
        <button type="button" className="project-button" data-back-to-posts onClick={() => setPeople(false)}>{t('socialBackToPosts')}</button>
        <FollowsPanel onPerson={setWho} />
      </div>) : <>
        {online && posts === null && !failed && <p className="loading-line" role="status" data-loading>{t('loading')}</p>}
        {online && posts && (feed.length ? (
          <div className="social-list" data-timeline={view} data-sort={sort}>
            {feed.map(entry => entry.kind === 'post' ? <PostCard key={`post:${entry.item.id}`} post={entry.item} onOpen={() => setOpen(entry.item.id)} onPerson={() => setWho(entry.item.author)} />
              : entry.kind === 'ravelry' ? <RavelryCard key={entry.key} item={entry.item} look="feed" connect={throughApp(ravelry)} /> : <FriendCard key={entry.key} item={entry.item} />)}
            {moreButton}
          </div>
        ) : chosenCraft ? ((!craftShown || next) && (
          <div className="social-list" data-timeline={view} data-sort={sort}>
            {!craftShown && <p className="project-hint" data-empty-craft>{t('homeNoneForCraft')}</p>}
            {moreButton}
          </div>
        )) : <>
          <p className="project-hint" data-empty>{t(view === 'following' ? 'socialNothingFollowing' : view === 'mine' ? 'socialNothingMine' : 'socialNothingYet')}</p>
          {/* ST-164 R2: a page of Ravelry friends' activity may hold nothing that can be shown here, while Ravelry has more. */}
          {moreButton}
        </>)}
        {view === 'all' && online && (byDate
          ? <RavelryInFeed found={posts === null ? { ...ravelry, loading: false } : ravelry} by={{ craft: chosenCraft }} />   /* one turning line at a time */
          : posts !== null && <RavelryFrom found={ravelry} by={{ craft: chosenCraft }} look="feed" />)}
        {ravelryGroupLast && endBlock}
        {view === 'following' && online && posts !== null && (byDate ? <FriendsQuiet found={friends.found} /> : (
          friends.found.activities.length > 0 || friends.more ? (
            <section className="ravelry-group" data-ravelry-friends>
              <h2>{t('ravelryFriendsTitle')}</h2>
              {friends.found.activities.length > 0 && <div className="ravelry-items">{friends.found.activities.map(item => <FriendCard key={item.id} item={item} />)}</div>}
              {friendsGroupLast && endBlock}
            </section>
          ) : <><FriendsQuiet found={friends.found} />{friendsGroupLast && endBlock}</>))}
      </>}
      {open && <PostView key={open} id={open} me={me} onClose={() => setOpen(null)} onChanged={() => void load(view, sort)} onSettings={onSettings}
        onPerson={person => { setOpen(null); setWho(person); }} onWiden={post => { setOpen(null); setWriting({ from: post }); }} />}
      {who && <PersonView key={who.id} who={who} me={me} onClose={() => setWho(null)} onOpen={post => { setWho(null); setOpen(post); }} />}
      {postSlot && newPost && createPortal(newPost, postSlot)}
      {online && wide && trendingSlot && createPortal(trending, trendingSlot)}
      {writing && me && <Composer me={me} from={writing.from} onClose={() => setWriting(null)} onPosted={post => { void load(view, sort); setOpen(post.id); }} />}
      {ravelryOpen && <RavelryPatternDialog key={ravelryOpen.id} pattern={ravelryOpen} onClose={() => setRavelryOpen(null)} />}
    </div>
    </OpenRavelryDetails.Provider>
  );
}
