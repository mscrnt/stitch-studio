/** The first start: the account that manages all others. */
import { useState, type FormEvent } from 'react';
import { ask, problemText, type SignedIn } from '../household/api.ts';
import NewPassword, { useNewPassword } from '../household/NewPassword.tsx';
import { useApp } from '../projects/app.ts';
import { SignInCard } from './LoginPage.tsx';

export default function SetupPage() {
  const { login, t } = useApp();
  const [username, setUsername] = useState('admin');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const fresh = useNewPassword();

  const create = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    if (fresh.problem) { setError(t(fresh.problem)); return; }
    setError('');
    setBusy(true);
    try { await login((await ask<SignedIn>('POST', '/setup/admin', { username: username.trim(), password: fresh.first })).user); } catch (problem) { setError(problemText(t, problem)); }
    setBusy(false);
  };
  return (
    <SignInCard title={t('setupTitle')}>
      <form className="login-form" onSubmit={create}>
        <div className="login-field">
          <label htmlFor="setup-username">{t('username')}</label>
          <input id="setup-username" autoFocus autoComplete="username" value={username} disabled={busy} onChange={event => setUsername(event.target.value)} />
        </div>
        <NewPassword value={fresh} disabled={busy} fieldClass="login-field" />
        {error && <p className="login-error" role="alert">{error}</p>}
        <button type="submit" className="login-btn" disabled={busy || !username.trim() || !fresh.first || !fresh.second}>{t(busy ? 'saving' : 'setupCreate')}</button>
      </form>
    </SignInCard>
  );
}
