/** Settings, Mail server. Only administrators get here. Opening it sends nothing. */
import { useCallback, useEffect, useState, type InputHTMLAttributes } from 'react';
import { Check } from 'lucide-react';
import { problemText, when } from '../household/api.ts';
import { ApiError } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { Field, FormDialog } from '../stash/parts.tsx';
import { getLanguageLocale } from '../utils/translations.js';
import { FIELDS, changeMail, getMail, testMail, testWelcome, type MailChange, type MailField, type MailSettings } from './api.ts';
import '../household/household.css';
import '../access/access.css';

type Form = Record<MailField, string>;
const formOf = (saved: MailSettings) => Object.fromEntries(FIELDS.map(key => [key, saved[key]])) as Form;

function WelcomeDialog({ saved, onSaved, onClose }: { saved: MailSettings; onSaved: (now: MailSettings) => void; onClose: () => void }) {
  const { t } = useApp();
  const [before] = useState({ subject: saved.mail_tmpl_welcome_subject || t('defaultWelcomeSubject'), text: saved.mail_tmpl_welcome_body || t('defaultWelcomeBody') });
  const [subject, setSubject] = useState(before.subject);
  const [text, setText] = useState(before.text);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [sent, setSent] = useState(false);
  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError('');
    setSent(false);
    try { await work(); } catch (problem) { setError(problemText(t, problem)); }
    setBusy(false);
  };
  const save = async () => {
    if (!`${subject}${text}`.includes('{USERNAME}')) { setError(t('requiredTokenMissing').replace('{TOKEN}', '{USERNAME}')); return; }
    onSaved(await changeMail(saved.revision, { mail_tmpl_welcome_subject: subject, mail_tmpl_welcome_body: text }));
    onClose();
  };
  return (
    <FormDialog title={t('welcomeEmail')} action={t('saveTemplate')} t={t} wide busy={busy} dirty={subject !== before.subject || text !== before.text} error={error} disabled={!subject.trim() || !text.trim()}
      onSubmit={() => void run(save)} onClose={onClose}>
      <Field label={t('emailSubject')}><input value={subject} maxLength={200} onChange={event => setSubject(event.target.value)} /></Field>
      <Field label={t('emailBody')} hint={t('mailTokens')}><textarea rows={10} value={text} maxLength={10_000} onChange={event => setText(event.target.value)} /></Field>
      <p><button type="button" className="project-button" disabled={busy || !subject.trim()} onClick={() => void run(async () => { await testWelcome(subject, text); setSent(true); })}>{t('mailTestOwn')}</button></p>
      {sent && <p role="status">{t('mailTestOk')}</p>}
    </FormDialog>
  );
}

export default function MailSection() {
  const { t, language } = useApp();
  const [saved, setSaved] = useState<MailSettings | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  /** Never what is stored, only what is typed now. Null takes the stored one away. */
  const [password, setPassword] = useState<string | null>('');
  const [failed, setFailed] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [to, setTo] = useState('');
  const [testing, setTesting] = useState<'' | 'busy' | 'sent'>('');
  const [testError, setTestError] = useState('');
  const [welcome, setWelcome] = useState(false);

  const show = (now: MailSettings) => { setSaved(now); setForm(formOf(now)); setPassword(''); };
  const load = useCallback(() => { getMail().then(now => { show(now); setFailed(''); }, problem => setFailed(problemText(t, problem))); }, [language]);
  useEffect(load, [load]);
  if (!saved || !form) return (
    <div className="settings-section">
      <h3 className="section-heading">{t('adminMail')}</h3>
      {failed ? <p className="project-error" role="alert">{failed} <button type="button" className="project-button" onClick={load}>{t('saveRetryNow')}</button></p> : <p className="loading-text">{t('loading')}</p>}
    </div>
  );

  const managed = (key: string) => saved.environment_managed.includes(key);
  const set = (key: MailField, value: string) => { setForm({ ...form, [key]: value }); setDone(false); };
  const change: MailChange = Object.fromEntries(FIELDS.filter(key => form[key] !== saved[key]).map(key => [key, form[key]]));
  if (password !== '') change.mail_password = password;
  const same = Object.keys(change).length === 0;
  const save = async (what: MailChange) => {
    setBusy(true);
    setError('');
    setDone(false);
    try {
      show(await changeMail(saved.revision, what));
      setDone(true);
      setTesting('');
      setTestError('');
    } catch (problem) {
      if (problem instanceof ApiError && problem.code === 'mail_stale' && problem.current) show(problem.current as MailSettings);   // nobody saves over a change that they have not seen
      setError(problemText(t, problem));
    }
    setBusy(false);
  };
  const test = async () => {
    setTesting('busy');
    setTestError('');
    try { await testMail(to.trim()); setTesting('sent'); } catch (problem) { setTestError(problemText(t, problem)); setTesting(''); }
    getMail().then(now => setSaved(now), () => undefined);
  };
  const text = (key: MailField, label: string, more: InputHTMLAttributes<HTMLInputElement> = {}, hint?: string) => (
    <Field label={label} hint={managed(key) ? t('mailManagedField') : hint}>
      <input name={key} value={form[key]} disabled={managed(key)} maxLength={320} autoComplete="off" spellCheck={false} autoCapitalize="off" onChange={event => set(key, event.target.value)} {...more} />
    </Field>
  );
  const on = saved.mail_enabled === 'true', here = window.location.origin;
  return (
    <div className="settings-section mail-section">
      <h3 className="section-heading">{t('adminMail')}</h3>
      <p className="settings-row-sub">{t('mailDesc')}</p>
      <p className="project-note" role="status" data-mail-state={saved.links_problem || 'ready'}>
        <strong>{t('accessNow')}</strong> {saved.links_problem ? `${t(`household_mail_${saved.links_problem}`)} ${t('mailNotReady')}` : t('mailReady')}
      </p>
      {saved.last && <p className="project-hint" data-mail-last={saved.last.problem || 'sent'}>{fill(t(saved.last.problem ? 'mailLastFailed' : 'mailLastSent'), { time: when(saved.last.at, getLanguageLocale(language)) })}
        {saved.last.problem && ` ${t(`household_mail_${saved.last.problem}`)}`}</p>}
      {saved.environment_managed.length > 0 && <p className="project-hint">{t('mailManagedEnvironment')}</p>}
      {on && !managed('mail_enabled') && <p><button type="button" className="project-button" data-mail-off disabled={busy} onClick={() => void save({ mail_enabled: 'false' })}>{t('mailTurnOff')}</button></p>}

      <form onSubmit={event => { event.preventDefault(); if (!same && !busy) void save(change); }}>
        <label className="access-choice">
          <input type="checkbox" name="mail_enabled" checked={form.mail_enabled === 'true'} disabled={managed('mail_enabled')} onChange={event => set('mail_enabled', String(event.target.checked))} />
          <span><strong>{t('mailEnable')}</strong><small>{t('mailEnableSub')}</small></span>
        </label>
        {text('mail_host', t('mailHost'), { placeholder: 'smtp.example.com' })}
        <Field label={t('mailSecurity')} hint={managed('mail_security') ? t('mailManagedField') : undefined}>
          <select name="mail_security" value={form.mail_security} disabled={managed('mail_security')} onChange={event => set('mail_security', event.target.value)}>
            <option value="starttls">{t('mailSecurityStarttls')}</option>
            <option value="ssl">{t('mailSecuritySsl')}</option>
            <option value="none">{t('mailSecurityNone')}</option>
          </select>
        </Field>
        {form.mail_security === 'none' && <p className="project-note" data-mail-open role="status">{t('mailSecurityNoneText')}</p>}
        {text('mail_port', t('mailPort'), { inputMode: 'numeric', maxLength: 5 })}
        {text('mail_username', t('mailUsername'))}
        <Field label={t('mailPassword')} hint={managed('mail_password') ? t('mailManagedField') : password === null ? t('mailPasswordGone') : saved.mail_password_set ? t('mailPasswordKept') : undefined}>
          <input name="mail_password" type="password" autoComplete="new-password" maxLength={1024} value={password ?? ''} disabled={managed('mail_password')}
            onChange={event => { setPassword(event.target.value); setDone(false); }} />
        </Field>
        {saved.mail_password_set && !managed('mail_password') && password !== null && (
          <p><button type="button" className="project-button" onClick={() => { setPassword(null); setDone(false); }}>{t('mailPasswordRemove')}</button></p>
        )}
        {text('mail_from', t('mailFrom'), { placeholder: 'Stitch Studio <stitch@example.com>' })}
        {text('mail_origin', t('mailOrigin'), { placeholder: 'https://stitch.example.com', inputMode: 'url' }, t('mailOriginHint'))}
        {!managed('mail_origin') && form.mail_origin !== here && (
          <p><button type="button" className="project-button mail-here" onClick={() => set('mail_origin', here)}>{fill(t('mailOriginHere'), { address: here })}</button></p>
        )}
        <label className="access-choice">
          <input type="checkbox" name="mail_announcements_enabled" checked={form.mail_announcements_enabled === 'true'} disabled={managed('mail_announcements_enabled')}
            onChange={event => set('mail_announcements_enabled', String(event.target.checked))} />
          <span><strong>{t('emailUpdateNotes')}</strong><small>{t('emailUpdateNotesSub')}</small></span>
        </label>
        {error && <p className="project-error" role="alert">{error}</p>}
        <button type="submit" className="project-button project-button--main" disabled={busy || same}>{t(busy ? 'saving' : 'save')}</button>
        {done && same && <span className="access-saved" role="status"><Check size={16} aria-hidden="true" /> {t('accessSaved')}</span>}
      </form>

      <h4 className="subsection-heading">{t('mailTestTitle')}</h4>
      <p className="settings-row-sub">{t('mailTestText')}</p>
      <form onSubmit={event => { event.preventDefault(); if (testing !== 'busy') void test(); }}>
        <Field label={t('testAddress')} hint={same ? undefined : t('mailTestSaveFirst')}>
          <input type="email" name="mail_test" maxLength={254} autoComplete="email" value={to} onChange={event => { setTo(event.target.value); setTesting(''); }} />
        </Field>
        <button type="submit" className="project-button" disabled={testing === 'busy' || !to.trim() || !same || Boolean(saved.problem)}>{t(testing === 'busy' ? 'sending' : 'sendTestEmail')}</button>
      </form>
      {testing === 'sent' && <p role="status" data-mail-tested>{t('mailTestOk')}</p>}
      {testError && <p className="project-error" role="alert">{testError}</p>}

      <h4 className="subsection-heading">{t('welcomeEmail')}</h4>
      <p className="settings-row-sub">{t('welcomeEmailSub')}</p>
      <p><button type="button" className="project-button" data-mail-welcome onClick={() => setWelcome(true)}>{t('mailWelcomeEdit')}</button></p>
      {welcome && <WelcomeDialog saved={saved} onSaved={show} onClose={() => setWelcome(false)} />}
    </div>
  );
}
