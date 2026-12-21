/** People: somebody's page as one may see it, and one's own follow requests, followers and the people one follows.
 * There is no list of everybody: a person is opened from a post or comment of theirs. */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { Check, UserMinus, UserPlus, X } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { useStatus } from '../offline/Offline.tsx';
import { FormDialog } from '../stash/parts.tsx';
import { decide, explain, follow, follows as listFollows, guestPerson, person as loadPerson, type Follows, type Mine, type Person, type PersonPage } from './api.ts';
import { Avatar, Name, PostCard } from './parts.tsx';
import { named } from './api.ts';
import { BlockDialog, ReportDialog, SafetyButtons } from '../moderation/Dialogs.tsx';

export function PersonView({ who, me, guest = false, onClose, onOpen, onSignIn }: {
  who: Person; me: Mine | null; guest?: boolean; onClose: () => void; onOpen: (post: string) => void; onSignIn?: () => void;
}) {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [page, setPage] = useState<PersonPage | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [safety, setSafety] = useState<'report' | 'block' | null>(null);
  const [blocked, setBlocked] = useState(false);
  const turn = useRef(0);
  const load = useCallback(async (before?: string | null) => {
    const mine = ++turn.current;
    try {
      const found = await (guest ? guestPerson(who.id, before) : loadPerson(who.id, before));
      if (mine !== turn.current) return;
      setPage(now => before && now ? { ...found, posts: [...now.posts, ...found.posts] } : found);
      setError('');
    } catch (problem) { if (mine === turn.current) setError(explain(problem, t, 'socialLoadFailed')); }
  }, [who.id, guest, language]);
  useEffect(() => { if (online || guest) void load(); return () => { turn.current += 1; }; }, [online, load]);
  const ask = async (wanted: boolean) => {
    setBusy(true);
    setError('');
    try { const answer = await follow(who.id, wanted); setPage(now => now && { ...now, following: answer.following }); } catch (problem) { setError(explain(problem, t)); }
    setBusy(false);
  };
  const taking = Boolean(me?.profile && me.profile.state === 'on');
  return (
    <FormDialog title={named(page?.person ?? who)} t={t} wide local={guest} busy={busy} error={error} onClose={onClose}
      action={guest ? t('guestSignIn') : undefined} onSubmit={guest ? onSignIn : undefined}>
      <div className="social-person" data-person-page={who.id}>
        <header className="social-post-head"><Avatar who={page?.person ?? who} guest={guest} size={56} /> <Name who={page?.person ?? who} /></header>
        {page && (page.open ? (page.bio ? <p className="social-body" data-bio>{page.bio}</p> : null) : <p className="project-hint" data-closed-profile>{t('socialProfileClosed')}</p>)}
        {page && !guest && !page.mine && (taking ? (
          <div className="household-actions" data-follow-state={page.following}>
            {page.following === 'none' && <button type="button" className="project-button project-button--main" onClick={() => void ask(true)} data-follow><UserPlus size={16} /> {t('socialFollow')}</button>}
            {page.following === 'pending' && <><span className="project-hint">{t('socialFollowPending')}</span>
              <button type="button" className="project-button" onClick={() => void ask(false)} data-cancel-follow>{t('socialFollowCancel')}</button></>}
            {page.following === 'approved' && <><span className="project-badge project-badge--active">{t('socialFollowing')}</span>
              <button type="button" className="project-button" onClick={() => void ask(false)} data-unfollow><UserMinus size={16} /> {t('socialUnfollow')}</button></>}
          </div>
        ) : <p className="project-hint">{t('socialNeedProfile')}</p>)}
        {page && !guest && !page.mine && <p className="project-hint">{t('socialFollowGrantsNothing')}</p>}
        {page && !page.mine && <div className="household-actions" data-person-safety>
          <SafetyButtons guest={guest} onSignIn={onSignIn} report={() => setSafety('report')} blocking={() => setSafety('block')} />
        </div>}
        {page && (page.posts.length ? <div className="social-list">{page.posts.map(item => <PostCard key={item.id} post={item} guest={guest} onOpen={() => onOpen(item.id)} />)}</div>
          : <p className="project-hint" data-no-posts>{t('socialNoPostsHere')}</p>)}
        {page?.next && <button type="button" className="project-button" onClick={() => void load(page.next)} data-more>{t('socialMore')}</button>}
      </div>
      {safety === 'report' && <ReportDialog kind="profile" subject={who.id} onClose={() => setSafety(null)} />}
      {safety === 'block' && <BlockDialog target={{ person: who.id }} name={named(page?.person ?? who)} onDone={() => setBlocked(true)}
        onClose={() => { setSafety(null); if (blocked) onClose(); }} />}
    </FormDialog>
  );
}

/** Requests to follow oneself, one's followers and whom one follows. Letting somebody in shows them posts for followers, nothing else. */
export function FollowsPanel({ onPerson }: { onPerson: (who: Person) => void }) {
  const { t, language } = useApp();
  const [shown, setShown] = useState<Follows | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => listFollows().then(found => { setShown(found); setError(''); }, problem => setError(explain(problem, t, 'socialLoadFailed'))), [language]);
  useEffect(() => { void load(); }, [load]);
  const act = async (work: () => Promise<Follows | unknown>) => {
    setBusy(true);
    setError('');
    try { const found = await work(); if (found && typeof found === 'object' && 'requests' in found) setShown(found as Follows); else await load(); } catch (problem) { setError(explain(problem, t)); }
    setBusy(false);
  };
  const row = (item: Follows['requests'][number], actions: ReactNode) => (
    <li key={item.request} className="social-follow" data-follow-row={item.person.id}>
      <button type="button" className="social-who" onClick={() => onPerson(item.person)}><Avatar who={item.person} size={32} /> <Name who={item.person} /></button>
      <div className="household-actions">{actions}</div>
    </li>
  );
  return (
    <div className="social-people" data-follows>
      {error && <p className="project-error" role="alert">{error} <button type="button" className="project-button" onClick={() => void load()}>{t('saveRetryNow')}</button></p>}
      <p className="project-hint">{t('socialFollowsText')}</p>
      <h3>{t('socialRequests')}</h3>
      {shown?.requests.length ? <ul className="shared-list">{shown.requests.map(item => row(item, <>
        <button type="button" className="project-button project-button--main" disabled={busy} onClick={() => void act(() => decide(item.request, 'approve'))} data-approve><Check size={16} /> {t('socialApprove')}</button>
        <button type="button" className="project-button" disabled={busy} onClick={() => void act(() => decide(item.request, 'decline'))} data-decline><X size={16} /> {t('socialDecline')}</button>
      </>))}</ul> : <p className="project-hint" data-no-requests>{t('socialNoRequests')}</p>}
      <h3>{t('socialFollowers')}</h3>
      {shown?.followers.length ? <ul className="shared-list">{shown.followers.map(item => row(item,
        <button type="button" className="project-button" disabled={busy} onClick={() => void act(() => decide(item.request, 'remove'))} data-remove-follower>{t('socialRemoveFollower')}</button>))}</ul>
        : <p className="project-hint">{t('socialNoFollowers')}</p>}
      <h3>{t('socialFollowingList')}</h3>
      {shown?.following.length ? <ul className="shared-list">{shown.following.map(item => row(item, <>
        {item.state === 'pending' && <span className="project-hint">{t('socialFollowPending')}</span>}
        <button type="button" className="project-button" disabled={busy} onClick={() => void act(() => follow(item.person.id, false))} data-stop-following>
          {t(item.state === 'pending' ? 'socialFollowCancel' : 'socialUnfollow')}</button>
      </>))}</ul> : <p className="project-hint">{t('socialFollowingNobody')}</p>}
    </div>
  );
}
