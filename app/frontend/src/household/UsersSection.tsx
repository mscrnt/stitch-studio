/** Settings, Users: who may use this Stitch Studio. Only administrators get here. */
import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { Check, Copy, Plus } from 'lucide-react';
import { Field, FormDialog } from '../stash/parts.tsx';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { getLanguageLocale } from '../utils/translations.js';
import {
  changeAccount, changeEmail, createAccount, deleteAccount, listAccounts, problemText, resetPassword, resetTwoFactor, sendWelcome, when, type Account, type Temporary,
} from './api.ts';
import './household.css';

type Action = 'email' | 'reset' | 'role' | 'disable' | 'enable' | 'twoFactor' | 'delete';

/** Shown once. Afterwards nobody can look it up, so it stays until it is closed on purpose. */
function TemporaryPassword({ name, given }: { name: string; given: Temporary }) {
  const { t, language } = useApp();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(given.temporary_password); setCopied(true); } catch { /* it can be selected and read */ }
  };
  return (
    <div role="status">
      <p>{fill(t('temporaryFor'), { name })}</p>
      <p className="temporary-password"><code>{given.temporary_password}</code>
        {navigator.clipboard && <button type="button" className="project-button" onClick={() => void copy()}>{copied ? <Check size={16} /> : <Copy size={16} />}{t(copied ? 'temporaryCopied' : 'temporaryCopy')}</button>}</p>
      <p className="project-hint">{fill(t('temporaryHint'), { time: when(given.temporary_until, getLanguageLocale(language)) })}</p>
    </div>
  );
}

function AddDialog({ onClose, onChanged }: { onClose: () => void; onChanged: () => void }) {
  const { t } = useApp();
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [admin, setAdmin] = useState(false);
  const [made, setMade] = useState<(Account & Temporary) | null>(null);
  const [mail, setMail] = useState<'' | 'sending' | 'sent'>('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const create = async () => {
    setBusy(true);
    setError('');
    try { setMade(await createAccount({ username, email, is_admin: admin })); onChanged(); } catch (problem) { setError(problemText(t, problem)); }
    setBusy(false);
  };
  const welcome = async () => {
    setMail('sending');
    setError('');
    try { await sendWelcome(made!.id); setMail('sent'); } catch { setMail(''); setError(t('welcomeFailed')); }
  };
  if (made) return (
    <FormDialog title={t('userCreated')} t={t} error={error} onClose={onClose}>
      <TemporaryPassword name={made.username} given={made} />
      {made.email && (mail === 'sent' ? <p role="status">{t('welcomeEmailSent')}</p> : <>
        <p className="project-hint">{t('welcomeNoPassword')}</p>
        <button type="button" className="project-button" disabled={mail === 'sending'} onClick={() => void welcome()}>{t(mail ? 'sending' : 'sendWelcomeEmail')}</button>
      </>)}
    </FormDialog>
  );
  return (
    <FormDialog title={t('addUser')} action={t('createUser')} t={t} busy={busy} dirty={Boolean(username.trim() || email.trim())} error={error} disabled={!username.trim()} onSubmit={() => void create()} onClose={onClose}>
      <Field label={t('username')}><input value={username} maxLength={80} autoComplete="off" onChange={event => setUsername(event.target.value)} /></Field>
      <Field label={`${t('email')} (${t('optional')})`}><input type="email" value={email} maxLength={254} autoComplete="off" onChange={event => setEmail(event.target.value)} /></Field>
      <label className="project-check"><input type="checkbox" checked={admin} onChange={event => setAdmin(event.target.checked)} /><span>{t('isAdmin')}</span></label>
      <p className="project-hint">{t('addUserHint')}</p>
    </FormDialog>
  );
}

function ActionDialog({ account, action, onClose, onChanged }: { account: Account; action: Action; onClose: () => void; onChanged: () => void }) {
  const { t } = useApp();
  const [email, setEmail] = useState(account.email);
  const [given, setGiven] = useState<Temporary | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const run: Record<Action, () => Promise<unknown>> = {
    email: () => changeEmail(account.id, email.trim()),
    reset: async () => setGiven(await resetPassword(account.id)),
    role: () => changeAccount(account.id, { is_admin: !account.is_admin }),
    disable: () => changeAccount(account.id, { active: false }),
    enable: () => changeAccount(account.id, { active: true }),
    twoFactor: () => resetTwoFactor(account.id),
    delete: () => deleteAccount(account.id),
  };
  const submit = async () => {
    setBusy(true);
    setError('');
    try {
      await run[action]();
      onChanged();
      if (action !== 'reset') { onClose(); return; }
    } catch (problem) { setError(problemText(t, problem)); }
    setBusy(false);
  };
  const role = account.is_admin ? 'userRoleMember' : 'userRoleAdmin';
  const name = { name: account.username };
  const title = t(action === 'role' ? role : `userAction_${action}`);
  if (given) return <FormDialog title={title} t={t} onClose={onClose}><TemporaryPassword name={account.username} given={given} /></FormDialog>;
  return (
    <FormDialog title={`${title}: ${account.username}`} action={title} t={t} busy={busy} error={error} onSubmit={() => void submit()} onClose={onClose}>
      {action === 'email' ? <Field label={t('emailAddress')} hint={t('leaveBlankToRemove')}><input type="email" value={email} maxLength={254} onChange={event => setEmail(event.target.value)} /></Field>
        : <p>{fill(t(action === 'role' ? `${role}Text` : `userAction_${action}Text`), name)}</p>}
      {(action === 'reset' || action === 'disable') && <p className="project-hint">{t('userOfflineCopies')}</p>}
    </FormDialog>
  );
}

export default function UsersSection() {
  const { t, user, language } = useApp();
  const [accounts, setAccounts] = useState<Account[] | null>(null);
  const [failed, setFailed] = useState('');
  const [open, setOpen] = useState<{ account: Account; action: Action } | 'add' | null>(null);
  const load = useCallback(() => {
    listAccounts().then(found => { setAccounts(found); setFailed(''); }, error => setFailed(problemText(t, error)));
  }, [language]);
  useEffect(load, [load]);

  const badge = (text: string, kind = '') => <span className={`project-badge ${kind}`}>{text}</span>;
  const button = (account: Account, action: Action, text: ReactNode) => (
    <button type="button" className="project-button" onClick={() => setOpen({ account, action })}>{text}</button>
  );
  return (
    <div className="settings-section">
      <div className="section-heading-row">
        <h3 className="section-heading">{t('userManagement')}</h3>
        <button type="button" className="project-button project-button--main" onClick={() => setOpen('add')}><Plus size={16} />{t('addUser')}</button>
      </div>
      <p className="settings-row-sub">{t('usersPrivate')}</p>
      {user.records_waiting && <p className="project-note">{t('recordsWaiting')}</p>}
      {failed && <p className="project-error" role="alert">{failed} <button type="button" className="project-button" onClick={load}>{t('saveRetryNow')}</button></p>}
      {!accounts && !failed && <p className="loading-text">{t('loading')}</p>}
      <ul className="household-list">
        {accounts?.map(account => {
          const own = account.id === user.id;
          return (
            <li key={account.id} className={account.active ? '' : 'household-off'}>
              <div className="household-who">
                <strong>{account.username}</strong>
                {own && badge(t('userYou'))}
                {badge(t(account.is_admin ? 'admin' : 'member'), account.is_admin ? 'project-badge--active' : '')}
                {!account.active && badge(t('userOff'))}
                {account.two_factor && badge(t('userTwoFactor'))}
                {account.temporary_until && badge(t('userTemporary'))}
                <small>{account.email || t('userNoEmail')}</small>
              </div>
              <details>
                <summary aria-label={`${t('userManage')}: ${account.username}`}>{t('userManage')}</summary>
                <div className="household-actions">
                  {button(account, 'email', t('userAction_email'))}
                  {!own && button(account, 'reset', t('userAction_reset'))}
                  {!own && button(account, 'role', t(account.is_admin ? 'userRoleMember' : 'userRoleAdmin'))}
                  {!own && account.two_factor && button(account, 'twoFactor', t('userAction_twoFactor'))}
                  {!own && button(account, account.active ? 'disable' : 'enable', t(account.active ? 'userAction_disable' : 'userAction_enable'))}
                  {!own && !account.active && button(account, 'delete', t('userAction_delete'))}
                </div>
                {own && <p className="project-hint">{t('userOwnHint')}</p>}
              </details>
            </li>
          );
        })}
      </ul>
      {open === 'add' && <AddDialog onClose={() => setOpen(null)} onChanged={load} />}
      {open && open !== 'add' && <ActionDialog {...open} onClose={() => setOpen(null)} onChanged={load} />}
    </div>
  );
}
