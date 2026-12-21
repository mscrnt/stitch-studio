/** Public posts for somebody who is not signed in, while the administrators let guests browse. Direct addresses:
 * #timeline, #post/<id> and #people/<id>. It sends no sign-in and keeps nothing; what is withdrawn is gone with the next look. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { LogIn } from 'lucide-react';
import AppBrand from '../components/AppBrand.jsx';
import { ApiError } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { explain, guestTimeline, type Person, type Post } from './api.ts';
import { PersonView } from './People.tsx';
import { PostCard } from './parts.tsx';
import PostView from './PostView.tsx';
import './social.css';

/** What the address asks for. */
export function guestTarget(hash: string): { post?: string; person?: string } | null {
  const [kind, id] = hash.replace(/^#/, '').split('/');
  if (kind === 'timeline') return {};
  if (kind === 'post' && id) return { post: decodeURIComponent(id) };
  if (kind === 'people' && id) return { person: decodeURIComponent(id) };
  return null;
}
const mark = (hash: string) => window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search + hash);

export default function GuestTimeline({ onSignIn }: { onSignIn: () => void }) {
  const { t, language } = useApp();
  const first = guestTarget(window.location.hash) ?? {};
  const [posts, setPosts] = useState<Post[] | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const [closed, setClosed] = useState(false);
  const [failed, setFailed] = useState('');
  const [open, setOpen] = useState<string | null>(first.post ?? null);
  const [who, setWho] = useState<Person | null>(first.person ? { id: first.person, username: '', name: '', avatar: null } : null);
  const turn = useRef(0);
  const load = useCallback(async (before?: string | null) => {
    const mine = ++turn.current;
    try {
      const page = await guestTimeline(before);
      if (mine !== turn.current) return;
      setPosts(now => (before && now ? [...now, ...page.posts] : page.posts));
      setNext(page.next);
      setClosed(false);
      setFailed('');
    } catch (problem) {
      if (mine !== turn.current) return;
      if (problem instanceof ApiError && problem.code === 'social_not_public') { setClosed(true); setPosts(null); setOpen(null); setWho(null); return; }
      setFailed(explain(problem, t, 'socialLoadFailed'));
    }
  }, [language]);
  useEffect(() => {
    void load();
    const back = () => { if (document.visibilityState === 'visible') void load(); };
    document.addEventListener('visibilitychange', back);
    return () => { turn.current += 1; document.removeEventListener('visibilitychange', back); };
  }, [load]);
  const show = (post: string | null) => { setOpen(post); setWho(null); mark(post ? `#post/${encodeURIComponent(post)}` : '#timeline'); };
  const person = (one: Person | null) => { setWho(one); setOpen(null); mark(one ? `#people/${encodeURIComponent(one.id)}` : '#timeline'); };
  return (
    <div className="guest-page">
      <header className="guest-bar">
        <AppBrand variant="login" />
        <button type="button" className="project-button project-button--main" onClick={onSignIn}><LogIn size={18} aria-hidden="true" /> {t('signIn')}</button>
      </header>
      <main id="page" tabIndex={-1} className="projects-page social-page" data-guest-timeline>
        <header className="projects-head"><div><h1>{t('socialPublicTitle')}</h1>{!closed && <p>{t('socialGuestIntro')}</p>}</div></header>
        {closed ? <p className="project-note" role="status" data-closed>{t('socialGuestClosed')}</p> : <>
          {failed && <p className="project-error" role="alert">{failed} <button type="button" className="project-button" onClick={() => void load()}>{t('saveRetryNow')}</button></p>}
          {posts && (posts.length ? <div className="social-list">
            {posts.map(item => <PostCard key={item.id} post={item} guest onOpen={() => show(item.id)} onPerson={() => person(item.author)} />)}
            {next && <button type="button" className="project-button" onClick={() => void load(next)} data-more>{t('socialMore')}</button>}
          </div> : <p className="project-hint" data-empty>{t('socialNothingPublic')}</p>)}
        </>}
      </main>
      {!closed && open && <PostView key={open} id={open} me={null} guest onClose={() => show(null)} onSignIn={onSignIn} onPerson={one => person(one)} />}
      {!closed && who && <PersonView key={who.id} who={who} me={null} guest onClose={() => person(null)} onOpen={post => show(post)} onSignIn={onSignIn} />}
    </div>
  );
}
