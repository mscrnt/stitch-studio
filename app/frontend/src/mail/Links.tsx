/** The pages before the sign-in that have to do with a mailbox: making an account with one, and a forgotten password. */
import { useEffect, useState, type FormEvent } from 'react';
import { problemText } from '../household/api.ts';
import NewPassword, { useNewPassword } from '../household/NewPassword.tsx';
import { SignInCard } from '../pages/LoginPage.tsx';
import { ApiError } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { askToJoin, checkJoining, checkReset, finishJoining, finishReset, forgotPassword } from './api.ts';

const is = (problem: unknown, ...codes: string[]) => problem instanceof ApiError && codes.includes(problem.code);

/** An address, and then the same words whoever it belongs to. `onSend` answers with other words only if they are about the server. */
function AskCard({ title, text, sent, onSend, onBack }: {
  title: string; text: string; sent: string; onSend: (address: string) => Promise<string | void>; onBack: () => void;
}) {
  const { t } = useApp();
  const [address, setAddress] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const send = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const to = address.trim();
    setBusy(true);
    setError('');
    setNote('');
    try { setNote(await onSend(to) || fill(sent, { address: to })); } catch (problem) { setError(problemText(t, problem)); }
    setBusy(false);
  };
  return (
    <SignInCard title={title}>
      <p className="login-2fa-hint">{text}</p>
      <form className="login-form" onSubmit={event => void send(event)}>
        <div className="login-field">
          <label htmlFor="mail-address">{t('emailAddress')}</label>
          <input id="mail-address" autoFocus type="email" autoComplete="email" maxLength={254} value={address} disabled={busy}
            onChange={event => { setAddress(event.target.value); setNote(''); }} />
        </div>
        {error && <p className="login-error" role="alert">{error}</p>}
        {note && <p className="login-2fa-hint" role="status" data-sent>{note}</p>}
        <button type="submit" className="login-btn" disabled={busy || !address.trim()}>{t(busy ? 'sending' : note ? 'mailSendAgain' : 'mailSendLink')}</button>
        <button type="button" className="login-back-link" onClick={onBack} disabled={busy}>{t('backToSignIn')}</button>
      </form>
    </SignInCard>
  );
}

export function EnrollCard({ onBack }: { onBack: () => void }) {
  const { t, language } = useApp();
  return <AskCard title={t('joinCreate')} text={t('joinMailText')} sent={t('joinMailSent')} onBack={onBack} onSend={async address => { await askToJoin(address, language); }} />;
}

export function ForgotCard({ canSend, onBack }: { canSend: boolean; onBack: () => void }) {
  const { t } = useApp();
  if (!canSend) return (
    <SignInCard title={t('forgotPassword')}>
      <p className="login-forgot-sent">{t('forgotAsk')}</p>
      <p className="login-forgot-sent">{t('forgotAdmin')}</p>
      <button type="button" className="login-back-link" onClick={onBack}>{t('backToSignIn')}</button>
    </SignInCard>
  );
  return <AskCard title={t('forgotPassword')} text={t('forgotMailText')} sent={t('forgotMailSent')} onBack={onBack}
    onSend={async address => ((await forgotPassword(address)).code === 'ask_administrator' ? t('forgotAsk') : undefined)} />;
}

/** What a link leads to. Opening it only looks; pressing the button uses it up. */
export function LinkCard({ link, kind, onDone, onAgain, onBack }: {
  link: string; kind: 'join' | 'reset';
  /** The account is there, or has its new password. Signing in is the next step, like always. */
  onDone: (username: string) => void;
  /** To ask for another link. */
  onAgain: () => void;
  onBack: () => void;
}) {
  const { t } = useApp();
  const joining = kind === 'join';
  const [about, setAbout] = useState('');
  const [username, setUsername] = useState('');
  const [state, setState] = useState<'looking' | 'ready' | 'unknown' | 'useless'>('looking');
  /** The button was pressed before. Then a link that does not work any more may have done its work. */
  const [tried, setTried] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const fresh = useNewPassword();

  const failed = (problem: unknown) => {
    setError(problemText(t, problem));
    if (is(problem, 'link_invalid', 'registration_closed', 'email_taken', 'setup_first')) setState('useless');
  };
  const look = () => {
    let current = true;
    setState('looking');
    setError('');
    (joining ? checkJoining(link).then(found => found.email) : checkReset(link).then(found => found.username)).then(found => {
      if (current) { setAbout(found); setState('ready'); }
    }, problem => { if (current) { setState('unknown'); failed(problem); } });
    return () => { current = false; };
  };
  useEffect(look, [link]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    if (fresh.problem) { setError(t(fresh.problem)); return; }
    setBusy(true);
    setError('');
    try {
      onDone((joining ? await finishJoining(link, username.trim(), fresh.first) : await finishReset(link, fresh.first)).username);
      return;
    } catch (problem) {
      failed(problem);
      if (is(problem, 'unreachable')) setError(t('linkUnsure'));
      setTried(true);
    }
    setBusy(false);
  };

  const title = t(joining ? 'joinCreate' : 'resetTitle');
  const back = <button type="button" className="login-back-link" onClick={onBack} disabled={busy}>{t('backToSignIn')}</button>;
  if (state !== 'ready') return (
    <SignInCard title={title}>
      {error ? <p className="login-error" role="alert">{error}</p> : <p className="login-2fa-hint" role="status">{t('loading')}</p>}
      {state === 'useless' && tried && <p className="login-2fa-hint" data-maybe-done>{t(joining ? 'linkMaybeJoined' : 'linkMaybeReset')}</p>}
      {state === 'unknown' && <button type="button" className="login-btn" onClick={() => { look(); }}>{t('saveRetryNow')}</button>}
      {state === 'useless' && <button type="button" className="login-btn" onClick={onAgain}>{t('linkAskAgain')}</button>}
      {back}
    </SignInCard>
  );
  return (
    <SignInCard title={title}>
      <p className="login-2fa-hint">{fill(t(joining ? 'joinMailChoose' : 'resetText'), joining ? { address: about } : { name: about })}</p>
      <form className="login-form" onSubmit={event => void submit(event)}>
        {joining
          ? (
            <div className="login-field">
              <label htmlFor="join-username">{t('username')}</label>
              <input id="join-username" autoFocus autoComplete="username" maxLength={80} value={username} disabled={busy} onChange={event => setUsername(event.target.value)} />
            </div>
          ) : <input type="text" hidden readOnly autoComplete="username" value={about} />}
        <NewPassword value={fresh} disabled={busy} fieldClass="login-field" />
        {error && <p className="login-error" role="alert">{error}</p>}
        <button type="submit" className="login-btn" disabled={busy || (joining && !username.trim()) || !fresh.first || !fresh.second}>{t(busy ? 'saving' : joining ? 'setupCreate' : 'resetSave')}</button>
        {back}
      </form>
    </SignInCard>
  );
}
