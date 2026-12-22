/** The timeline: posts one may see, newest first, from everybody or from the people one follows; and one's follows.
 * Online only. Nothing here reaches anybody's patterns, stash or projects. */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { PenSquare } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { useStatus } from '../offline/Offline.tsx';
import { explain, mine as loadMine, setState, timeline, type Full, type Mine, type Person, type Post } from './api.ts';
import Composer from './Composer.tsx';
import { guestTarget } from './GuestTimeline.tsx';
import { FollowsPanel, PersonView } from './People.tsx';
import { PostCard } from './parts.tsx';
import { received, type Received } from '../sharing/api.ts';
import { SharedViewer } from '../sharing/SharedPage.tsx';
import { fill } from '../projects/text.ts';
import PostView from './PostView.tsx';
import ScrollChrome from '../components/ScrollChrome.tsx';
import { RavelryCard, RavelryInFeed, useDiscovery } from '../ravelry/Discovery.tsx';
import { dated, newestFirst } from '../ravelry/discovery.ts';
import './social.css';

type Tab = 'all' | 'following' | 'people';

/** `leading`: controls of the page around this feed, such as Home's Feed and Shared, which share the feed's own bar. */
export default function TimelinePage({ onSettings, embedded=false, includeShares=false, leading=null, onOpenRecipe=()=>{} }: { onSettings: () => void; embedded?:boolean; includeShares?:boolean; leading?:ReactNode; onOpenRecipe?:(id:string)=>void }) {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [tab, setTab] = useState<Tab>('all');
  const [me, setMe] = useState<Mine | null>(null);
  const [posts, setPosts] = useState<Post[] | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const [failed, setFailed] = useState('');
  const [shares, setShares] = useState<Received[]>([]);
  const [shareFailed, setShareFailed] = useState(false);
  const [shared, setShared] = useState<Received|null>(null);
  const waiting = useRef(new Map<string,string>());
  // Opened from a link: the post or person in the address, which is taken out of it at once.
  const [open, setOpen] = useState<string | null>(() => guestTarget(window.location.hash)?.post ?? null);
  const [who, setWho] = useState<Person | null>(() => { const id = guestTarget(window.location.hash)?.person; return id ? { id, username: '', name: '', avatar: null } : null; });
  useEffect(() => { if (guestTarget(window.location.hash)) window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search); }, []);
  const [writing, setWriting] = useState<{ from?: Full } | null>(null);
  const turn = useRef(0);

  const load = useCallback(async (view: Tab, before?: string | null) => {
    if (view === 'people') return;
    const mine = ++turn.current;
    try {
      const [own, page] = await Promise.all([before ? Promise.resolve(null) : loadMine(), timeline(view, before)]);
      if (mine !== turn.current) return;   // an answer for an earlier look, or for whoever was signed in before
      if (own) setMe(own);
      setPosts(now => (before && now ? [...now, ...page.posts] : page.posts));
      setNext(page.next);
      setFailed('');
    } catch (problem) { if (mine === turn.current) setFailed(explain(problem, t, 'socialLoadFailed')); }
  }, [language]);
  useEffect(() => { if (online) void load(tab); return () => { turn.current += 1; }; }, [online, tab, load]);
  useEffect(() => { if (tab === 'people') loadMine().then(setMe, () => undefined); }, [tab]);
  const loadShares = useCallback(async () => {
    const mine = turn.current;
    try { const rows = await received(); if (mine === turn.current) { setShares(rows); setShareFailed(false); } }
    catch { if (mine === turn.current) setShareFailed(true); }
  }, []);
  useEffect(() => { if (online && includeShares && tab === 'all') void loadShares(); }, [online, includeShares, tab, loadShares]);
  const Heading = embedded ? 'h2' : 'h1';
  // Ravelry pattern metadata, if an operator set it up: the same list for everybody, asked for once. Nothing here
  // is anybody's post, and nothing of it reaches who may read what.
  const ravelry = useDiscovery(online && tab === 'all');
  // Shares are private feed items. Only the recipient's current LIVE projection is used.
  // Latest holds both sources: a Ravelry pattern stands by the day Ravelry says it was published.
  const feed = newestFirst([
    ...(posts??[]).map(post=>({kind:'post' as const,at:post.created_at,key:post.id,item:post})),
    ...(includeShares&&tab==='all'?shares.map(item=>({kind:'share' as const,at:item.shared_at,key:item.id,item})):[]),
    ...(tab==='all'?dated(ravelry.items).map(item=>({kind:'ravelry' as const,at:item.published as string,key:`ravelry:${item.id}`,item})):[]),
  ]);

  const taking = Boolean(me?.profile && me.profile.state === 'on');
  const [turning, setTurning] = useState(false);
  // Only one's own choice turns a profile on: here, as in My Account.
  const turnOn = async () => {
    setTurning(true);
    try { setMe(await setState('on')); setFailed(''); } catch (problem) { setFailed(explain(problem, t)); }
    setTurning(false);
  };
  const choose = (value: Tab) => { setTab(value); setPosts(null); };
  const newPost = taking && <button type="button" className="project-button project-button--main" onClick={() => setWriting({})} data-new-post><PenSquare size={18} /> {t('socialNewPost')}</button>;
  return (
    <div className={`projects-page social-page${embedded ? ' social-page--embedded' : ''}`}>
      {/* On Home the page has its own heading: the feed comes first, with one way to write a post. */}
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
      {/* One compact bar: where one is, what the feed shows, and the way to write a post. It slides out of the way
        * while somebody reads down the feed and comes back on a small push up. */}
      <ScrollChrome className="social-chrome" label={t('socialShow')}>
        {leading}
        <div className="social-filter-row">
          <div className="segmented social-tabs" role="tablist" aria-label={t('socialShow')}>
            {(['all', 'following', 'people'] as const).map(value => (
              <button key={value} type="button" role="tab" aria-selected={tab === value} data-tab={value}
                onClick={() => choose(value)}><span>{t(`socialTab_${value}`)}</span></button>
            ))}
          </div>
          <label className="social-tab-select" data-tab-select>
            <span className="visually-hidden">{t('socialShow')}</span>
            <select value={tab} onChange={event => choose(event.target.value as Tab)}>
              {(['all', 'following', 'people'] as const).map(value => <option key={value} value={value}>{t(`socialTab_${value}`)}</option>)}
            </select>
          </label>
          {embedded && newPost}
        </div>
      </ScrollChrome>
      {!online && <p className="project-hint">{t('socialNeedsConnection')}</p>}
      {failed && <p className="project-error" role="alert">{failed} <button type="button" className="project-button" onClick={() => void load(tab)}>{t('saveRetryNow')}</button></p>}
      {online&&shareFailed&&<p className="project-hint">{t('shareLoadFailed')} <button type="button" className="project-button" onClick={()=>void loadShares()}>{t('saveRetryNow')}</button></p>}
      {tab !== 'people' && online && posts === null && !failed && <p className="loading-line" role="status" data-loading>{t('loading')}</p>}
      {tab === 'people' ? (online && <FollowsPanel onPerson={setWho} />) : online && posts && (feed.length ? (
        <div className="social-list" data-timeline={tab}>
          {feed.map(entry=>entry.kind==='post'?<PostCard key={`post:${entry.item.id}`} post={entry.item} onOpen={()=>setOpen(entry.item.id)} onPerson={()=>setWho(entry.item.author)}/>:
            entry.kind==='ravelry'?<RavelryCard key={entry.key} item={entry.item}/>:
            <button type="button" className="home-share-card" key={`share:${entry.item.id}`} data-feed-share={entry.item.id} onClick={()=>setShared(entry.item)}>
              <span>{fill(t('homeSharedBy'),{name:entry.item.from})}</span><strong>{entry.item.title}</strong><span>{t(entry.item.kind==='pattern'?'tabRecipes':'tabInventory')}</span>
            </button>)}
          {next && <button type="button" className="project-button" onClick={() => void load(tab, next)} data-more>{t('socialMore')}</button>}
        </div>
      ) : <p className="project-hint" data-empty>{t(tab === 'following' ? 'socialNothingFollowing' : 'socialNothingYet')}</p>)}
      {tab === 'all' && online && <RavelryInFeed found={posts === null ? { ...ravelry, loading: false } : ravelry} />}   {/* one turning line at a time */}
      {open && <PostView key={open} id={open} me={me} onClose={() => setOpen(null)} onChanged={() => void load(tab)} onSettings={onSettings}
        onPerson={person => { setOpen(null); setWho(person); }} onWiden={post => { setOpen(null); setWriting({ from: post }); }} />}
      {who && <PersonView key={who.id} who={who} me={me} onClose={() => setWho(null)} onOpen={post => { setWho(null); setOpen(post); }} />}
      {writing && me && <Composer me={me} from={writing.from} onClose={() => setWriting(null)} onPosted={post => { void load(tab); setOpen(post.id); }} />}
      {shared&&<SharedViewer item={shared} waiting={waiting.current} onClose={()=>setShared(null)} onGone={()=>{setShares(now=>now.filter(item=>item.id!==shared.id));void loadShares();}} onOpenRecipe={onOpenRecipe}/>}
    </div>
  );
}
