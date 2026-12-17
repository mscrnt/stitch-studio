/** Settings, Guests and registration: what people without an account see, and how they get one. Only administrators get here. */
import { useCallback, useEffect, useState } from 'react';
import { Check, Copy, UserPlus } from 'lucide-react';
import { problemText, when } from '../household/api.ts';
import { ApiError } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { Field, FormDialog } from '../stash/parts.tsx';
import { getLanguageLocale } from '../utils/translations.js';
import { MODES, changePolicy, getPolicy, invite, listInvitations, withdraw, type Invitation, type Made, type Policy } from './api.ts';
import { invitationLink } from './invite.ts';
import '../household/household.css';
import './access.css';

function CopyButton({ text, label }: { text: string; label: string }) {
  const { t } = useApp();
  const [copied, setCopied] = useState(false);
  if (!navigator.clipboard) return null;   // without https. It can be selected and read
  const copy = async () => { try { await navigator.clipboard.writeText(text); setCopied(true); } catch { /* the same */ } };
  return <button type="button" className="project-button" onClick={() => void copy()}>{copied ? <Check size={16} /> : <Copy size={16} />}{copied ? t('temporaryCopied') : label}</button>;
}

function InviteDialog({ onClose, onChanged }: { onClose: () => void; onChanged: () => void }) {
  const { t, language } = useApp();
  const [username, setUsername] = useState('');
  const [days, setDays] = useState(7);
  const [made, setMade] = useState<Made | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const create = async () => {
    setBusy(true);
    setError('');
    try { setMade(await invite(days, username.trim())); onChanged(); } catch (problem) { setError(problemText(t, problem)); }
    setBusy(false);
  };
  if (made) return (
    <FormDialog title={t('inviteMade')} t={t} onClose={onClose}>
      <p>{made.username ? fill(t('inviteFor'), { name: made.username }) : t('inviteForAnybody')}</p>
      <p className="temporary-password invite-link"><code>{invitationLink(made.invitation)}</code><CopyButton text={invitationLink(made.invitation)} label={t('inviteCopyLink')} /></p>
      <p className="project-hint">{fill(t('inviteOnce'), { time: when(made.expires_at, getLanguageLocale(language)) })}</p>
    </FormDialog>
  );
  return (
    <FormDialog title={t('inviteSomebody')} action={t('inviteCreate')} t={t} busy={busy} dirty={Boolean(username.trim())} error={error} onSubmit={() => void create()} onClose={onClose}>
      <Field label={`${t('inviteName')} (${t('optional')})`} hint={t('inviteNameHint')}><input value={username} maxLength={80} autoComplete="off" onChange={event => setUsername(event.target.value)} /></Field>
      <Field label={t('inviteDays')}>
        <select value={days} onChange={event => setDays(Number(event.target.value))}>
          {[1, 7, 30].map(count => <option key={count} value={count}>{t(`inviteDays_${count}`)}</option>)}
        </select>
      </Field>
      <p className="project-hint">{t('inviteHint')}</p>
    </FormDialog>
  );
}

function Invitations() {
  const { t, language } = useApp();
  const [list, setList] = useState<Invitation[] | null>(null);
  const [failed, setFailed] = useState('');
  const [inviting, setInviting] = useState(false);
  const [taking, setTaking] = useState<Invitation | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const load = useCallback(() => {
    listInvitations().then(answer => { setList(answer.invitations); setFailed(''); }, problem => setFailed(problemText(t, problem)));
  }, [language]);
  useEffect(load, [load]);
  const takeBack = async () => {
    setBusy(true);
    setError('');
    try { await withdraw(taking!.id); setTaking(null); } catch (problem) { setError(problemText(t, problem)); }
    setBusy(false);
    load();
  };
  const name = (item: Invitation) => item.username || t('inviteAnybody');
  const time = (value: string) => when(value, getLanguageLocale(language));
  const row = (item: Invitation) => (
    <li key={item.id} className={item.state === 'open' ? '' : 'household-off'}>
      <div className="household-who">
        <strong>{name(item)}</strong>
        <span className={`project-badge ${item.state === 'open' ? 'project-badge--active' : ''}`}>{t(`inviteState_${item.state}`)}</span>
        <small>{item.state === 'used' ? fill(t('inviteUsedBy'), { name: item.used_by || '–', time: time(item.closed_at!) }) : fill(t('inviteUntil'), { time: time(item.expires_at) })}
          {item.created_by && <> · {fill(t('inviteBy'), { name: item.created_by })}</>}</small>
      </div>
      {item.state === 'open' && <div className="household-actions"><button type="button" className="project-button" aria-label={`${t('inviteWithdraw')}: ${name(item)}`} onClick={() => { setError(''); setTaking(item); }}>{t('inviteWithdraw')}</button></div>}
    </li>
  );
  const open = list?.filter(item => item.state === 'open') ?? [], past = list?.filter(item => item.state !== 'open') ?? [];
  return (
    <>
      <div className="section-heading-row access-invitations">
        <h4 className="subsection-heading">{t('invitations')}</h4>
        <button type="button" className="project-button project-button--main" onClick={() => setInviting(true)}><UserPlus size={16} />{t('inviteSomebody')}</button>
      </div>
      <p className="settings-row-sub">{t('invitationsText')}</p>
      {failed && <p className="project-error" role="alert">{failed} <button type="button" className="project-button" onClick={load}>{t('saveRetryNow')}</button></p>}
      {list && !open.length && <p className="project-hint">{t('invitationsNone')}</p>}
      {open.length > 0 && <ul className="household-list" data-invitations="open">{open.map(row)}</ul>}
      {past.length > 0 && <details className="access-past"><summary>{fill(t('invitationsPast'), { count: past.length })}</summary><ul className="household-list" data-invitations="past">{past.map(row)}</ul></details>}
      {inviting && <InviteDialog onClose={() => setInviting(false)} onChanged={load} />}
      {taking && (
        <FormDialog title={t('inviteWithdraw')} action={t('inviteWithdraw')} t={t} busy={busy} error={error} onSubmit={() => void takeBack()} onClose={() => setTaking(null)}>
          <p>{fill(t('inviteWithdrawText'), { name: name(taking) })}</p>
        </FormDialog>
      )}
    </>
  );
}

export default function AccessSection() {
  const { t, language } = useApp();
  const [saved, setSaved] = useState<Policy | null>(null);
  const [wanted, setWanted] = useState<Policy | null>(null);
  const [failed, setFailed] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const load = useCallback(() => {
    getPolicy().then(policy => { setSaved(policy); setWanted(policy); setFailed(''); }, problem => setFailed(problemText(t, problem)));
  }, [language]);
  useEffect(load, [load]);

  const change = (part: Partial<Policy>) => { setWanted(before => ({ ...before!, ...part })); setDone(false); };
  const save = async () => {
    setBusy(true);
    setError('');
    try {
      const policy = await changePolicy(wanted!);
      setSaved(policy);
      setWanted(policy);
      setDone(true);
    } catch (problem) {
      const current = problem instanceof ApiError && problem.code === 'policy_stale' ? problem.current as Policy | undefined : undefined;
      if (current) { setSaved(current); setWanted(current); }   // nobody saves over a change that they have not seen
      setError(problemText(t, problem));
    }
    setBusy(false);
  };
  const same = !saved || !wanted || (['registration_mode', 'allow_guest_browsing', 'community_visible_to_guests'] as const).every(key => saved[key] === wanted[key]);
  return (
    <div className="settings-section access-section">
      <h3 className="section-heading">{t('accessTitle')}</h3>
      {failed && <p className="project-error" role="alert">{failed} <button type="button" className="project-button" onClick={load}>{t('saveRetryNow')}</button></p>}
      {!saved && !failed && <p className="loading-text">{t('loading')}</p>}
      {saved && wanted && (
        <form onSubmit={event => { event.preventDefault(); void save(); }}>
          <p className="project-note" data-effective role="status">
            <strong>{t('accessNow')}</strong> {t(saved.registration_mode === 'open' && !saved.effective.mail ? 'accessNow_openNoMail' : `accessNow_${saved.registration_mode}`)} {t(saved.effective.community ? 'accessNowCommunity' : 'accessNowClosed')}
          </p>
          <fieldset className="access-choices" disabled={busy}>
            <legend>{t('accessRegistration')}</legend>
            {MODES.map(mode => (
              <label key={mode} className="access-choice">
                <input type="radio" name="registration" value={mode} checked={wanted.registration_mode === mode} onChange={() => change({ registration_mode: mode })} />
                <span><strong>{t(`accessMode_${mode}`)}</strong><small>{t(`accessMode_${mode}Text`)}</small></span>
              </label>
            ))}
            {wanted.registration_mode === 'open' && !saved.effective.mail && <p className="project-note" data-no-mail role="status">{t('accessNeedsMail')}</p>}
            <p className="project-hint">{t('accessRegistrationHint')}</p>
          </fieldset>
          <fieldset className="access-choices" disabled={busy}>
            <legend>{t('accessGuests')}</legend>
            <label className="access-choice">
              <input type="checkbox" name="guests" checked={wanted.allow_guest_browsing} onChange={event => change({ allow_guest_browsing: event.target.checked })} />
              <span><strong>{t('accessGuestsAllow')}</strong><small>{t('accessGuestsAllowText')}</small></span>
            </label>
            <label className="access-choice">
              <input type="checkbox" name="community" checked={wanted.community_visible_to_guests} onChange={event => change({ community_visible_to_guests: event.target.checked })} />
              <span><strong>{t('accessCommunity')}</strong><small>{t('accessCommunityText')}</small></span>
            </label>
            {wanted.community_visible_to_guests && !wanted.allow_guest_browsing && <p className="project-note" data-no-effect role="status">{t('accessNoEffect')}</p>}
          </fieldset>
          {error && <p className="project-error" role="alert">{error}</p>}
          <button type="submit" className="project-button project-button--main" disabled={busy || same}>{t(busy ? 'saving' : 'save')}</button>
          {done && same && <span className="access-saved" role="status"><Check size={16} aria-hidden="true" /> {t('accessSaved')}</span>}
        </form>
      )}
      <Invitations />
    </div>
  );
}
