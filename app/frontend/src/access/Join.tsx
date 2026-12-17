/** Becoming a member, before the sign-in: with an invitation, by oneself, or after an administrator said yes. */
import { useEffect, useState, type FormEvent } from 'react';
import { ask, problemText, type SignedIn } from '../household/api.ts';
import NewPassword, { useNewPassword } from '../household/NewPassword.tsx';
import { finishSignOut } from '../offline/session.ts';
import { SignInCard } from '../pages/LoginPage.tsx';
import { ApiError } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { checkInvitation, register } from './api.ts';
import { codeIn } from './invite.ts';
import './access.css';

/** Only in the memory of this page: with it, "look again" needs no typing. */
export interface Applicant { username: string; password: string; state: 'pending' | 'rejected' }

const STATES: Record<string, Applicant['state']> = { account_pending: 'pending', account_rejected: 'rejected' };
/** What an answer to the right password says about somebody who was not let in, or null. */
export const standing = (error: unknown): Applicant['state'] | null => (error instanceof ApiError && STATES[error.code]) || null;

/** `password`: the one that was typed for it. */
type Entered = (answer: SignedIn, password: string) => Promise<void>;

/**
 * A browser repeats a request whose connection broke, and tells nobody. Then the first one has made the account and the
 * answer to the second is one of these. So does the answer to somebody who tries again after there was none at all.
 */
const DONE_BEFORE = ['username_taken', 'invitation_invalid', 'registration_closed', 'registration_full'];
/** The account is theirs if the password they chose opens it. Null: it is not. */
async function already(wanted: { username: string; password: string }): Promise<SignedIn | null> {
  try {
    const answer = await ask<Partial<SignedIn>>('POST', '/auth/login', wanted);
    return answer.user ? answer as SignedIn : null;   // with a second factor it is somebody who was here long before
  } catch (problem) {
    if (problem instanceof ApiError && ['wrong_sign_in', 'too_many_attempts'].includes(problem.code)) return null;
    throw problem;
  }
}

export function CodeCard({ onCode, onBack }: { onCode: (code: string) => void; onBack: () => void }) {
  const { t } = useApp();
  const [text, setText] = useState('');
  const submit = (event: FormEvent) => { event.preventDefault(); if (codeIn(text)) onCode(codeIn(text)); };
  return (
    <SignInCard title={t('joinInvited')}>
      <form className="login-form" onSubmit={submit}>
        <div className="login-field">
          <label htmlFor="invitation">{t('joinCode')}</label>
          <input id="invitation" autoFocus autoComplete="off" autoCapitalize="off" spellCheck={false} maxLength={2000} value={text} onChange={event => setText(event.target.value)} />
        </div>
        <button type="submit" className="login-btn" disabled={!codeIn(text)}>{t('joinNext')}</button>
        <button type="button" className="login-back-link" onClick={onBack}>{t('backToSignIn')}</button>
      </form>
    </SignInCard>
  );
}

export default function Join({ code, asks, onEntered, onWaiting, onBack }: {
  code: string;
  /** Without an invitation an administrator decides first. */
  asks: boolean;
  onEntered: Entered; onWaiting: (applicant: Applicant) => void; onBack: () => void;
}) {
  const { t, language } = useApp();
  const [username, setUsername] = useState('');
  const [bound, setBound] = useState(false);
  /** 'invalid': this invitation is of no use any more. 'ready' also without one. */
  const [invitation, setInvitation] = useState<'looking' | 'ready' | 'unknown' | 'invalid'>(code ? 'looking' : 'ready');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const fresh = useNewPassword();

  const look = () => {
    if (!code) return undefined;
    let current = true;
    setInvitation('looking');
    setError('');
    checkInvitation(code).then(found => {
      if (!current) return;
      setInvitation('ready');
      if (found.username) { setUsername(found.username); setBound(true); }
    }, problem => {
      if (!current) return;
      setInvitation(problem instanceof ApiError && problem.code === 'invitation_invalid' ? 'invalid' : 'unknown');
      setError(problemText(t, problem));
    });
    return () => { current = false; };
  };
  useEffect(look, [code]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    if (fresh.problem) { setError(t(fresh.problem)); return; }
    const wanted = { username: username.trim(), password: fresh.first };
    setError('');
    setBusy(true);
    try {
      await finishSignOut();   // a session that was left offline ends before another one starts
      const answer = await register({ ...wanted, language, ...(code ? { invitation: code } : {}) }).catch(async problem => {
        const own = problem instanceof ApiError && DONE_BEFORE.includes(problem.code) ? await already(wanted) : null;
        if (own) return own;
        throw problem;
      });
      if (answer.user) await onEntered(answer as SignedIn, wanted.password); else onWaiting({ ...wanted, state: 'pending' });
    } catch (problem) {
      const state = standing(problem);
      if (state) { onWaiting({ ...wanted, state }); return; }
      if (problem instanceof ApiError && problem.code === 'unreachable') setError(t('joinUnsure')); else setError(problemText(t, problem));
      if (problem instanceof ApiError && problem.code === 'invitation_invalid') setInvitation('invalid');
    }
    setBusy(false);
  };

  const back = <button type="button" className="login-back-link" onClick={onBack} disabled={busy}>{t('backToSignIn')}</button>;
  if (invitation !== 'ready') return (
    <SignInCard title={t('joinInvited')}>
      {error ? <p className="login-error" role="alert">{error}</p> : <p className="login-2fa-hint" role="status">{t('loading')}</p>}
      {invitation === 'unknown' && <button type="button" className="login-btn" onClick={() => { look(); }}>{t('saveRetryNow')}</button>}
      {back}
    </SignInCard>
  );
  return (
    <SignInCard title={t(code ? 'joinInvited' : asks ? 'joinAsk' : 'joinCreate')}>
      <p className="login-2fa-hint">{t(code ? 'joinInvitedText' : asks ? 'joinAskText' : 'joinCreateText')}</p>
      <form className="login-form" onSubmit={event => void submit(event)}>
        <div className="login-field">
          <label htmlFor="join-username">{t('username')}</label>
          <input id="join-username" autoFocus={!bound} autoComplete="username" maxLength={80} value={username} disabled={busy} readOnly={bound} aria-describedby={bound ? 'join-bound' : undefined}
            onChange={event => setUsername(event.target.value)} />
          {bound && <small id="join-bound" className="password-rule">{t('joinBound')}</small>}
        </div>
        <NewPassword value={fresh} disabled={busy} fieldClass="login-field" />
        {error && <p className="login-error" role="alert">{error}</p>}
        <button type="submit" className="login-btn" disabled={busy || !username.trim() || !fresh.first || !fresh.second}>{t(busy ? 'joinSending' : !code && asks ? 'joinAskSend' : 'setupCreate')}</button>
        {back}
      </form>
    </SignInCard>
  );
}

/** How a request stands. The server tells only who knows the name and the password, and this is nothing more than trying to sign in again. */
export function WaitingCard({ applicant, onEntered, onBack }: { applicant: Applicant; onEntered: Entered; onBack: () => void }) {
  const { t } = useApp();
  const [state, setState] = useState(applicant.state);
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const again = async () => {
    setBusy(true);
    setNote('');
    setError('');
    try {
      await finishSignOut();
      await onEntered(await ask<SignedIn>('POST', '/auth/login', { username: applicant.username, password: applicant.password }), applicant.password);
      return;
    } catch (problem) {
      const now = standing(problem);
      if (now) { setState(now); setNote(now === 'pending' ? t('joinStillWaiting') : ''); } else setError(problemText(t, problem));
    }
    setBusy(false);
  };
  return (
    <SignInCard title={t(state === 'pending' ? 'joinWaiting' : 'joinDeclined')}>
      <p className="login-forgot-sent" role="status">{t(state === 'pending' ? 'joinWaitingText' : 'joinDeclinedText')}</p>
      {note && <p className="login-2fa-hint" role="status">{note}</p>}
      {error && <p className="login-error" role="alert">{error}</p>}
      {state === 'pending' && <button type="button" className="login-btn" onClick={() => void again()} disabled={busy}>{t('joinLookAgain')}</button>}
      <button type="button" className="login-back-link" onClick={onBack} disabled={busy}>{t('backToSignIn')}</button>
    </SignInCard>
  );
}
