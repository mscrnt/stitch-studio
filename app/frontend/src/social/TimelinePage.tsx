/** The timeline: posts one may see, newest first, from everybody or from the people one follows; and one's follows.
 * Online only. Nothing here reaches anybody's patterns, stash or projects. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { PenSquare } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { useStatus } from '../offline/Offline.tsx';
import { explain, mine as loadMine, timeline, type Full, type Mine, type Person, type Post } from './api.ts';
import Composer from './Composer.tsx';
import { guestTarget } from './GuestTimeline.tsx';
import { FollowsPanel, PersonView } from './People.tsx';
import { PostCard } from './parts.tsx';
import PostView from './PostView.tsx';
import './social.css';

type Tab = 'all' | 'following' | 'people';

export default function TimelinePage({ onSettings }: { onSettings: () => void }) {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [tab, setTab] = useState<Tab>('all');
  const [me, setMe] = useState<Mine | null>(null);
  const [posts, setPosts] = useState<Post[] | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const [failed, setFailed] = useState('');
  // Opened from a link: the post or person in the address, which is taken out of it at once.
  const [open, setOpen] = useState<string | null>(() => guestTarget(window.location.hash)?.post ?? null);
  const [who, setWho] = useState<Person | null>(() => { const id = guestTarget(window.location.hash)?.person; return id ? { id, name: '', avatar: null } : null; });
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

  const taking = Boolean(me?.profile && me.profile.state === 'on');
  return (
    <div className="projects-page social-page">
      <header className="projects-head">
        <div><h1>{t('socialTitle')}</h1><p>{t('socialIntro')}</p></div>
        {taking && <button type="button" className="project-button project-button--main" onClick={() => setWriting({})} data-new-post><PenSquare size={18} /> {t('socialNewPost')}</button>}
      </header>
      {me && !me.profile && <p className="project-note" data-no-profile>{t('socialNoProfile')} <button type="button" className="project-button" onClick={onSettings}>{t('socialSetUp')}</button></p>}
      {me?.profile?.state === 'off' && <p className="project-note" data-profile-off>{t('socialProfileIsOff')} <button type="button" className="project-button" onClick={onSettings}>{t('shareToSettings')}</button></p>}
      <div className="shared-tabs" role="tablist">
        {(['all', 'following', 'people'] as const).map(value => (
          <button key={value} type="button" role="tab" aria-selected={tab === value} className={`project-button ${tab === value ? 'project-button--main' : ''}`} data-tab={value}
            onClick={() => { setTab(value); setPosts(null); }}>{t(`socialTab_${value}`)}</button>
        ))}
      </div>
      {!online && <p className="project-hint">{t('socialNeedsConnection')}</p>}
      {failed && <p className="project-error" role="alert">{failed} <button type="button" className="project-button" onClick={() => void load(tab)}>{t('saveRetryNow')}</button></p>}
      {tab === 'people' ? (online && <FollowsPanel onPerson={setWho} />) : posts && (posts.length ? (
        <div className="social-list" data-timeline={tab}>
          {posts.map(item => <PostCard key={item.id} post={item} onOpen={() => setOpen(item.id)} onPerson={() => setWho(item.author)} />)}
          {next && <button type="button" className="project-button" onClick={() => void load(tab, next)} data-more>{t('socialMore')}</button>}
        </div>
      ) : <p className="project-hint" data-empty>{t(tab === 'following' ? 'socialNothingFollowing' : 'socialNothingYet')}</p>)}
      {open && <PostView key={open} id={open} me={me} onClose={() => setOpen(null)} onChanged={() => void load(tab)} onSettings={onSettings}
        onPerson={person => { setOpen(null); setWho(person); }} onWiden={post => { setOpen(null); setWriting({ from: post }); }} />}
      {who && <PersonView key={who.id} who={who} me={me} onClose={() => setWho(null)} onOpen={post => { setWho(null); setOpen(post); }} />}
      {writing && me && <Composer me={me} from={writing.from} onClose={() => setWriting(null)} onPosted={post => { void load(tab); setOpen(post.id); }} />}
    </div>
  );
}
