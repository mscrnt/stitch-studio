import {browserStorage} from '../utils/preview.mjs';
/**
 * Signing in, for the whole window or on top of work that is still open:
 * name and password, then a code if the account has a second factor, then a new
 * password if the one just used is temporary. Nothing of the app opens before that.
 * For the whole window it is also where somebody without an account begins: with an invitation, by
 * registering, or as a guest, whatever the administrators allow.
 */
import { useEffect, useRef, useState, useSyncExternalStore, type FormEvent, type ReactNode } from 'react';
import GuestPage from '../access/GuestPage.tsx';
import GuestTimeline, { guestTarget } from '../social/GuestTimeline.tsx';
import { patternWanted } from '../community/link.ts';
import Join, { CodeCard, WaitingCard, standing, type Applicant } from '../access/Join.tsx';
import { access, type Access } from '../access/api.ts';
import { invited } from '../access/invite.ts';
import AppBrand from '../components/AppBrand.jsx';
import { ask, problemText, type SignedIn } from '../household/api.ts';
import NewPassword, { useNewPassword } from '../household/NewPassword.tsx';
import { EnrollCard, ForgotCard, LinkCard } from '../mail/Links.tsx';
import { afterSignIn, mailed, purposeOf, tellWelcome } from '../mail/link.ts';
import { finishSignOut } from '../offline/session.ts';
import { ApiError } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import '../household/household.css';
import './LoginPage.css';

type Step = 'password' | 'code' | 'change' | 'forgot' | 'join' | 'enroll' | 'link' | 'invitation' | 'waiting' | 'guest' | 'social';
/** The address of the page for guests, for a link or a bookmark. */
const GUESTS = '#community';
const markAddress = (hash: string) => window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search + hash);

export function SignInCard({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="login-page">
      <div className="login-card">
        <div className="login-logo"><AppBrand variant="login" /></div>
        <h1 className="login-subtitle">{title}</h1>
        {children}
      </div>
    </div>
  );
}

/** `overlay`: on top of work that is still open. Then this is about the person whose work that is, and about nobody new. */
export default function LoginPage({ overlay = false }: { overlay?: boolean }) {
  const { login, signInNote, t } = useApp();
  const [step, setStep] = useState<Step>(signInNote.reason === 'change_password' ? 'change' : 'password');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [challenge, setChallenge] = useState('');
  const [code, setCode] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const fresh = useNewPassword();
  // After a reload nobody remembers the temporary password, so it is asked for.
  const [known, setKnown] = useState(false);
  const codeField = useRef<HTMLInputElement>(null);
  useEffect(() => { if (step === 'code') codeField.current?.focus(); }, [step]);
  useEffect(() => { if (signInNote.reason === 'change_password') setStep('change'); }, [signInNote]);   // found out only after this page was open

  const [offered, setOffered] = useState<Access | null>(null);
  const patternShown = useRef(false);
  const [applicant, setApplicant] = useState<Applicant | null>(null);
  const { code: opened } = useSyncExternalStore(invited.subscribe, invited.get);
  const [invitation, setInvitation] = useState('');
  const { code: fromMail } = useSyncExternalStore(mailed.subscribe, mailed.get);
  const [link, setLink] = useState('');
  const [note, setNote] = useState('');
  useEffect(() => {
    let current = true;
    const look = () => access().then(found => {
      if (!current) return;
      setOffered(found);
      if (!overlay && window.location.hash === GUESTS) setStep(before => (before === 'password' ? 'guest' : before));
      // ST-181: a shared pattern, once. Signing in from there keeps its address, so the pattern opens for the member (App.jsx).
      if (!overlay && found.community && patternWanted(window.location.hash) && !patternShown.current) {
        patternShown.current = true;
        setStep(before => (before === 'password' ? 'guest' : before));
      }
      if (!overlay && found.social && guestTarget(window.location.hash)) setStep(before => (before === 'password' ? 'social' : before));
    }, () => undefined);   // signing in works all the same
    void look();
    window.addEventListener('online', look);
    return () => { current = false; window.removeEventListener('online', look); };
  }, [overlay]);
  // From here on it belongs to this page, so it is gone with it.
  useEffect(() => { if (opened && !overlay) { invited.set({ code: '' }); setInvitation(opened); setStep('join'); } }, [opened, overlay]);
  // One that confirms an address waits until its account is signed in, see App.jsx.
  useEffect(() => { if (fromMail && !overlay && !afterSignIn(fromMail)) { mailed.set({ code: '' }); setLink(fromMail); setNote(''); setStep('link'); } }, [fromMail, overlay]);

  const go = (next: Step) => { setStep(next); setError(''); setCode(''); };
  const leave = () => { setInvitation(''); setLink(''); setApplicant(null); if (window.location.hash === GUESTS || guestTarget(window.location.hash)) markAddress(''); go('password'); };
  const run = async (event: FormEvent, work: () => Promise<void>) => {
    event.preventDefault();
    if (busy) return;
    setError('');
    setBusy(true);
    try { await work(); } catch (problem) {
      const state = overlay ? null : standing(problem);
      if (state) { setApplicant({ username, password, state }); setPassword(''); go('waiting'); setBusy(false); return; }
      setError(problemText(t, problem));
      setCode('');
      if (problem instanceof ApiError && problem.code === 'challenge_expired') setStep('password');
    }
    setBusy(false);
  };
  const enter = async (answer: SignedIn, typed = password) => {
    try { browserStorage().removeItem('knitting_token'); } catch { /* not stored */ }
    if (answer.user.must_change_password) { setPassword(typed); setKnown(true); go('change'); } else { if (window.location.hash === GUESTS) markAddress(''); await login(answer.user); }
  };

  const signIn = (event: FormEvent) => run(event, async () => {
    await finishSignOut();   // a session that was left offline ends before the next one starts
    const answer = await ask<SignedIn & { needs_2fa?: boolean; challenge_token: string }>('POST', '/auth/login', { username, password });
    if (answer.needs_2fa) { setChallenge(answer.challenge_token); go('code'); } else { await enter(answer); }
  });
  const confirm = (event: FormEvent) => run(event, async () => {
    await enter(await ask<SignedIn>('POST', '/auth/2fa/challenge', { challenge_token: challenge, code }));
  });
  const change = (event: FormEvent) => run(event, async () => {
    if (fresh.problem) { setError(t(fresh.problem)); return; }
    // A welcome goes along: the first password is what proves its address, and the new password ends the link.
    const welcome = fromMail && purposeOf(fromMail) === 'welcome' ? fromMail : '';
    const answer = await ask<SignedIn & { email_confirmed?: string; email_problem?: string }>('PUT', '/auth/change-password',
      { old_password: password, new_password: fresh.first, ...(welcome ? { mail_link: welcome } : {}) });
    if (welcome) mailed.set({ code: '' });
    await enter(answer);
    if (welcome) tellWelcome(answer.user.id, answer.email_confirmed ?? '', answer.email_problem ?? '');   // now that it is their visit
  });
  const other = async () => {
    await ask('POST', '/auth/logout', {}).catch(() => undefined);
    setPassword('');
    setKnown(false);
    fresh.clear();
    go('password');
  };
  const back = (act: () => void, text = t('backToSignIn')) => <button type="button" className="login-back-link" onClick={act} disabled={busy}>{text}</button>;
  const problem = error && <p className="login-error" role="alert">{error}</p>;

  if (step === 'guest') return <GuestPage onSignIn={leave} />;
  if (step === 'social') return <GuestTimeline onSignIn={leave} />;
  if (step === 'invitation') return <CodeCard onCode={text => invited.set({ code: text })} onBack={leave} />;
  if (step === 'join') return (
    <Join key={invitation} code={invitation} onEntered={enter} onBack={leave}
      onWaiting={who => { setApplicant(who); go('waiting'); }} />
  );
  if (step === 'waiting' && applicant) return <WaitingCard applicant={applicant} onEntered={enter} onBack={leave} />;
  if (step === 'forgot') return <ForgotCard canSend={Boolean(offered?.recovery)} onBack={() => go('password')} />;
  if (step === 'enroll') return <EnrollCard onBack={leave} />;
  if (step === 'link') {
    const kind = purposeOf(link) === 'reset' ? 'reset' : 'join';
    const signInAs = (name: string) => { setUsername(name); setPassword(''); setNote(t(kind === 'reset' ? 'resetDone' : 'joinMailDone')); leave(); };
    return <LinkCard key={link} link={link} kind={kind} onDone={signInAs} onBack={leave} onAgain={() => { setLink(''); go(kind === 'reset' ? 'forgot' : offered?.open_signup ? 'enroll' : 'password'); }} />;
  }
  if (step === 'code') return (
    <SignInCard title={t('twoFA')}>
      <form className="login-form" onSubmit={confirm}>
        <div className="login-field">
          <label htmlFor="totp">{t('twoFAEnterCode')}</label>
          <input id="totp" ref={codeField} className="login-totp-input" inputMode="numeric" maxLength={6} autoComplete="one-time-code" value={code} disabled={busy}
            onChange={event => setCode(event.target.value.replace(/\D/g, ''))} />
        </div>
        {problem}
        <button type="submit" className="login-btn" disabled={busy || code.length !== 6}>{t(busy ? 'signingIn' : 'signIn')}</button>
        {back(() => go('password'))}
      </form>
    </SignInCard>
  );
  if (step === 'change') return (
    <SignInCard title={t('changeTitle')}>
      <p className="login-2fa-hint" role="status">{t('changeText')}</p>
      {signInNote.waiting && <p className="login-2fa-hint" role="status">{t('signInWaiting')}</p>}
      <form className="login-form" onSubmit={change}>
        {!known && (
          <div className="login-field">
            <label htmlFor="temporary-password">{t('temporaryPassword')}</label>
            <input id="temporary-password" type="password" autoComplete="current-password" value={password} disabled={busy} onChange={event => setPassword(event.target.value)} />
          </div>
        )}
        <NewPassword value={fresh} disabled={busy} fieldClass="login-field" />
        {problem}
        <button type="submit" className="login-btn" disabled={busy || !password || !fresh.first || !fresh.second}>{t(busy ? 'saving' : 'changeSave')}</button>
        {back(() => void other(), t('changeOther'))}
      </form>
    </SignInCard>
  );
  return (
    <SignInCard title={t('signInTitle')}>
      {signInNote.reason && signInNote.reason !== 'change_password' && <p className="login-2fa-hint" role="status">{t(`signIn_${signInNote.reason}`)}</p>}
      {signInNote.waiting && <p className="login-2fa-hint" role="status">{t('signInWaiting')}</p>}
      {note && <p className="login-2fa-hint" role="status" data-note>{note}</p>}
      {fromMail && afterSignIn(fromMail) && <p className="login-2fa-hint" role="status" data-confirms>{t(purposeOf(fromMail) === 'welcome' ? 'emailWelcomeSignIn' : 'emailSignInFirst')}</p>}
      <form className="login-form" onSubmit={signIn}>
        <div className="login-field">
          <label htmlFor="username">{t('username')}</label>
          <input id="username" autoFocus autoComplete="username" value={username} disabled={busy} onChange={event => setUsername(event.target.value)} />
        </div>
        <div className="login-field">
          <label htmlFor="password">{t('password')}</label>
          <input id="password" type="password" autoComplete="current-password" value={password} disabled={busy} onChange={event => setPassword(event.target.value)} />
        </div>
        {problem}
        <button type="submit" className="login-btn" disabled={busy || !username || !password}>{t(busy ? 'signingIn' : 'signIn')}</button>
        {back(() => go('forgot'), t('forgotPassword'))}
      </form>
      {offered && !overlay && (
        <div className="login-more">
          {offered.registration_mode === 'approval_required' && <button type="button" data-join onClick={() => go('join')}>{t('joinAsk')}</button>}
          {offered.open_signup && <button type="button" data-enroll onClick={() => { setNote(''); go('enroll'); }}>{t('joinCreate')}</button>}
          {offered.registration_mode === 'open' && !offered.open_signup && <p data-no-signup>{t('joinNoMail')}</p>}
          {offered.registration_mode === 'invite_only' && <p>{t('joinInviteOnly')}</p>}
          {!offered.open_signup && <button type="button" data-invitation onClick={() => go('invitation')}>{t('joinHaveInvitation')}</button>}
          {offered.community && <button type="button" data-guest onClick={() => { markAddress(GUESTS); go('guest'); }}>{t('communityBrowse')}</button>}
          {offered.social && <button type="button" data-guest-social onClick={() => { markAddress('#timeline'); go('social'); }}>{t('socialBrowse')}</button>}
        </div>
      )}
    </SignInCard>
  );
}
