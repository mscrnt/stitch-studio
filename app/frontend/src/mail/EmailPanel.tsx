/** Settings, My Account: the address that a link for a forgotten password can go to. */
import { useCallback, useEffect, useState, useSyncExternalStore } from 'react';
import { problemText, when } from '../household/api.ts';
import { Signal } from '../offline/session.ts';
import { currentVisit, isCurrent, onVisitEnd, shownVisit } from '../offline/visit.ts';
import { ApiError, isOver, isUnreachable } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { Field, FormDialog } from '../stash/parts.tsx';
import { getLanguageLocale } from '../utils/translations.js';
import { changeAddress, checkAddress, confirmAddress, ownAddress, type OwnAddress } from './api.ts';
import { forgetWelcome, mailed, welcomed } from './link.ts';
import '../household/household.css';

/** How often an address was confirmed in this window, so that the panel behind the dialog looks again. */
const confirmed = new Signal({ times: 0 });

export default function EmailPanel() {
  const { t, language } = useApp();
  const { times } = useSyncExternalStore(confirmed.subscribe, confirmed.get);
  const [own, setOwn] = useState<OwnAddress | null>(null);
  const [failed, setFailed] = useState('');
  const [open, setOpen] = useState<'change' | 'remove' | null>(null);
  const [address, setAddress] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => { ownAddress().then(found => { setOwn(found); setFailed(''); }, problem => setFailed(problemText(t, problem))); }, [language]);
  useEffect(load, [load, times]);

  const begin = (what: 'change' | 'remove', text = '') => { setOpen(what); setAddress(text); setPassword(''); setError(''); };
  const submit = async () => {
    setBusy(true);
    setError('');
    try { setOwn(await changeAddress(password, open === 'remove' ? '' : address.trim())); setOpen(null); } catch (problem) { setError(problemText(t, problem)); }
    setBusy(false);
  };
  const unproven = own && own.entered !== own.verified ? own.entered : '';
  return (
    <section className="own-address" data-own-address>
      <h4 className="subsection-heading">{t('emailAddress')}</h4>
      <p className="settings-row-sub">{t('emailOwnText')}</p>
      {failed && <p className="project-error" role="alert">{failed} <button type="button" className="project-button" onClick={load}>{t('saveRetryNow')}</button></p>}
      {own && <>
        {own.verified && <p className="email-address"><strong>{own.verified}</strong> <span className="project-badge project-badge--active">{t('emailConfirmed')}</span></p>}
        {!own.verified && !own.entered && <p className="project-hint">{t('userNoEmail')}</p>}
        {unproven && <p className="project-note">{fill(t(own.verified ? 'emailEnteredOther' : 'emailEntered'), { address: unproven })}</p>}
        {own.waiting && <p className="project-note" role="status" data-waiting>{fill(t('emailWaiting'), { address: own.waiting.address, time: when(own.waiting.expires_at, getLanguageLocale(language)) })}</p>}
        {!own.available && <p className="project-hint">{t('emailNoMail')}</p>}
        {(own.available || own.verified || own.entered) && <div className="household-actions">
          {own.available && <button type="button" className="project-button" data-email="change" onClick={() => begin('change', own.waiting?.address || unproven)}>{t(own.verified ? 'emailChange' : 'emailConfirm')}</button>}
          {(own.verified || own.entered) && <button type="button" className="project-button" data-email="remove" onClick={() => begin('remove')}>{t('emailRemove')}</button>}
        </div>}
      </>}
      {open && (
        <FormDialog title={t(open === 'remove' ? 'emailRemove' : 'emailConfirm')} action={t(open === 'remove' ? 'emailRemove' : 'mailSendLink')} t={t} busy={busy} dirty={Boolean(password)} error={error}
          disabled={!password || (open === 'change' && !address.trim())} onSubmit={() => void submit()} onClose={() => setOpen(null)}>
          {open === 'remove' ? <p>{t('emailRemoveText')}</p>
            : <Field label={t('emailAddress')} hint={t('emailChangeHint')}><input type="email" autoComplete="email" maxLength={254} value={address} onChange={event => setAddress(event.target.value)} /></Field>}
          <Field label={t('currentPassword')}><input type="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} /></Field>
        </FormDialog>
      )}
    </section>
  );
}

/** A link that was opened while somebody is signed in. Only the account that asked for it can use it. */
export function ConfirmDialog({ link }: { link: string }) {
  const { t, user } = useApp();
  /** What the server says this link is about. Nobody can confirm before they have seen it. */
  const [address, setAddress] = useState('');
  const [again, setAgain] = useState(0);
  const [done, setDone] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(false);
  const setProblem = (problem: unknown) => {
    if (isOver(problem)) return;   // this sign-in ended. The next one asks again
    setError(problemText(t, problem));
    setRetry(isUnreachable(problem));
    if (problem instanceof ApiError && problem.status >= 400 && problem.status < 500) setAddress('');   // this link does nothing here
  };
  const visit = useSyncExternalStore(onVisitEnd, shownVisit);
  useEffect(() => {
    let current = true;
    setError('');
    setRetry(false);
    setAddress('');
    checkAddress(link).then(found => { if (current) setAddress(found.email); }, problem => { if (current) setProblem(problem); });
    return () => { current = false; };
  }, [link, again, visit]);
  const confirm = async () => {
    setBusy(true);
    setError('');
    try {
      setDone((await confirmAddress(link)).verified);
    } catch (problem) { setProblem(problem); }
    confirmed.set({ times: confirmed.get().times + 1 });   // also if the answer was lost: the panel shows how it is
    setBusy(false);
  };
  const close = () => mailed.set({ code: '' });
  if (done) return <FormDialog title={t('emailConfirm')} t={t} onClose={close}><p role="status">{fill(t('emailDone'), { address: done })}</p></FormDialog>;
  if (!address) return (
    <FormDialog title={t('emailConfirm')} action={t('saveRetryNow')} t={t} error={error} onSubmit={retry ? () => setAgain(again + 1) : undefined} onClose={close}>
      {!error && <p role="status">{t('loading')}</p>}
    </FormDialog>
  );
  return (
    <FormDialog title={t('emailConfirm')} action={t('emailConfirmNow')} t={t} busy={busy} error={error} onSubmit={() => void confirm()} onClose={close}>
      <p>{fill(t('emailConfirmText'), { name: user.username })}</p>
      <p className="email-address"><strong>{address}</strong></p>
    </FormDialog>
  );
}


/** Confirmed, or why not: said once. Also when the answer was lost, then from how the account stands. */
function WelcomeBox({ address, problem, onClose }: { address: string; problem: string; onClose: () => void }) {
  const { t } = useApp();
  return (
    <FormDialog title={t('welcomeTitle')} t={t} onClose={onClose}>
      {address ? <p role="status" data-welcomed>{fill(t('welcomeDone'), { address })}</p>
        : <p role="alert">{t(problem === 'link_other_account' ? 'welcomeOtherAccount' : problem === 'email_taken' ? 'welcomeTaken' : 'welcomeEnded')}</p>}
    </FormDialog>
  );
}

/** After the first password, see LoginPage.tsx. Only to the account it was about; link.ts forgets it when that one leaves. */
export function WelcomeNote() {
  const { user } = useApp();
  const { address, problem, user: about } = useSyncExternalStore(welcomed.subscribe, welcomed.get);
  if ((!address && !problem) || about !== user.id) return null;
  return <WelcomeBox address={address} problem={problem} onClose={forgetWelcome} />;
}

/** A welcome opened by an account that has a password of its own. Signing in was all it asked for, so it is used at once. */
export function WelcomeDialog({ link }: { link: string }) {
  const { t } = useApp();
  const [done, setDone] = useState('');
  const [problem, setProblem] = useState('');
  const [error, setError] = useState('');
  const [again, setAgain] = useState(0);
  const visit = useSyncExternalStore(onVisitEnd, shownVisit);
  useEffect(() => {
    // An answer from a visit that ended says nothing any more: the next visit asks again, as itself.
    let current = true;
    const mine = currentVisit(), live = () => current && isCurrent(mine);
    setError('');
    setDone('');
    setProblem('');
    confirmAddress(link).then(found => { if (live()) setDone(found.verified); }, async (failure: unknown) => {
      if (!live() || isOver(failure)) return;
      if (isUnreachable(failure)) { setError(problemText(t, failure)); return; }
      const code = failure instanceof ApiError ? failure.code : '';
      // Used already, perhaps by this very window whose answer got lost: then the account says so.
      const own = code === 'link_invalid' ? await ownAddress().catch(() => null) : null;
      if (!live()) return;
      if (own?.verified && own.verified === own.entered) setDone(own.verified); else setProblem(code || 'link_invalid');
    }).finally(() => { if (live()) confirmed.set({ times: confirmed.get().times + 1 }); });
    return () => { current = false; };
  }, [link, again, visit]);
  const close = () => mailed.set({ code: '' });
  if (done || problem) return <WelcomeBox address={done} problem={problem} onClose={close} />;
  return (
    <FormDialog title={t('welcomeTitle')} action={error ? t('saveRetryNow') : undefined} t={t} error={error} onSubmit={error ? () => setAgain(again + 1) : undefined} onClose={close}>
      {!error && <p role="status">{t('loading')}</p>}
    </FormDialog>
  );
}
