/**
 * Signing in, for the whole window or on top of work that is still open:
 * name and password, then a code if the account has a second factor, then a new
 * password if the one just used is temporary. Nothing of the app opens before that.
 */
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import AppBrand from '../components/AppBrand.jsx';
import { ask, problemText, type SignedIn } from '../household/api.ts';
import NewPassword, { useNewPassword } from '../household/NewPassword.tsx';
import { finishSignOut } from '../offline/session.ts';
import { ApiError } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import '../household/household.css';
import './LoginPage.css';

type Step = 'password' | 'code' | 'change' | 'forgot';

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

export default function LoginPage() {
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

  const go = (next: Step) => { setStep(next); setError(''); setCode(''); };
  const run = async (event: FormEvent, work: () => Promise<void>) => {
    event.preventDefault();
    if (busy) return;
    setError('');
    setBusy(true);
    try { await work(); } catch (problem) { setError(problemText(t, problem)); setCode(''); if (problem instanceof ApiError && problem.code === 'challenge_expired') setStep('password'); }
    setBusy(false);
  };
  const enter = async (answer: SignedIn) => {
    try { localStorage.removeItem('knitting_token'); } catch { /* not stored */ }
    if (answer.user.must_change_password) { setKnown(true); go('change'); } else { await login(answer.user); }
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
    await enter(await ask<SignedIn>('PUT', '/auth/change-password', { old_password: password, new_password: fresh.first }));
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

  if (step === 'forgot') return (
    <SignInCard title={t('forgotPassword')}>
      <p className="login-forgot-sent">{t('forgotAsk')}</p>
      <p className="login-forgot-sent">{t('forgotAdmin')}</p>
      {back(() => go('password'))}
    </SignInCard>
  );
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
    </SignInCard>
  );
}
