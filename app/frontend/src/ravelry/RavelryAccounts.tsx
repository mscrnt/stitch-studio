import { useEffect, useState } from 'react';
import { Check, Copy } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { ApiError, request } from '../projects/api.ts';
import { isCurrent } from '../offline/visit.ts';
import { fill } from '../projects/text.ts';
import { Field } from '../stash/parts.tsx';
import { replacesClient, type Accounts } from './connection.ts';
import { connectionError } from './errors.ts';
import './ravelry.css';

type Step = 'save' | 'remove';

function CopyAddress({ text }: { text: string }) {
  const { t } = useApp();
  const [copied, setCopied] = useState(false);
  if (!navigator.clipboard) return null;   // without https it can still be selected and read
  const copy = async () => { try { await navigator.clipboard.writeText(text); setCopied(true); } catch { /* the same */ } };
  return <button type="button" className="project-button" onClick={() => void copy()}>{copied ? <Check size={16} /> : <Copy size={16} />}{t(copied ? 'temporaryCopied' : 'ravelryCopyCallback')}</button>;
}

/** The operator's OAuth 2.1 app, with which each member connects their own Ravelry account. The secret is written only. */
export default function RavelryAccounts() {
  const { t, visit } = useApp();
  const [saved, setSaved] = useState<Accounts | null>(null);
  const [client, setClient] = useState(''), [secret, setSecret] = useState(''), [origin, setOrigin] = useState('');
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const [confirming, setConfirming] = useState<Step | null>(null);
  const show = (value: Accounts) => { setSaved(value); setClient(value.client_id); setSecret(''); setOrigin(value.origin); setConfirming(null); };
  useEffect(() => {
    let active = true;
    request<Accounts>('GET', '/admin/integrations/ravelry/accounts').then(value => { if (active) show(value); }, () => { if (active) setError(t('ravelryUnavailable')); });
    return () => { active = false; };
  }, [visit]);
  const run = async (step: Step) => {
    if (!saved) return;
    setBusy(true); setError(''); setNotice('');
    try {
      const body = step === 'remove' ? { version: saved.version, remove: true } : { version: saved.version, client_id: client, client_secret: secret, origin };
      const result = await request<Accounts>('PUT', '/admin/integrations/ravelry/accounts', body);
      if (isCurrent(visit)) { show(result); setNotice(t(step === 'remove' ? 'ravelryAccountsRemoved' : 'ravelryAccountsSaved')); }
    } catch (problem) {
      if (isCurrent(visit)) {
        setError(connectionError(t, problem)); setConfirming(null);
        if (problem instanceof ApiError && problem.code === 'ravelry_setup_changed' && problem.current) show(problem.current as Accounts);
      }
    } finally { if (isCurrent(visit)) setBusy(false); }
  };
  const dirty = !!saved && (!!secret || client !== saved.client_id || origin !== saved.origin);
  const save = () => {
    if (!saved || !dirty || busy) return;
    if (saved.connected_members > 0 && replacesClient(saved, client, secret, origin)) setConfirming('save');
    else void run('save');
  };
  const set = saved && (saved.client_id || saved.secret_set || saved.origin);
  return <section className="settings-section" data-ravelry-accounts>
    <h3 className="section-heading">{t('ravelryAccountsTitle')}</h3>
    <p className="project-hint">{t('ravelryAccountsIntro')}</p>
    <p><a href="https://www.ravelry.com/pro/developer" target="_blank" rel="noreferrer">{t('ravelryAccountsGetApp')}</a></p>
    {saved ? <form onSubmit={event => { event.preventDefault(); save(); }}>
      <p role="status" className={saved.ready ? 'status-success' : 'project-hint'} data-ravelry-ready={saved.ready ? 'yes' : 'no'}>
        {saved.ready ? fill(t('ravelryAccountsReady'), { n: saved.connected_members }) : t('ravelryAccountsNotReady')}</p>
      {!saved.secret_readable && <p role="alert" className="project-error">{t('ravelryAccountsSecretLost')}</p>}
      <fieldset disabled={busy} className="stash-fieldset">
        <Field label={t('ravelryClientId')}><input name="ravelry_client_id" autoComplete="off" spellCheck={false} maxLength={256} value={client} onChange={event => setClient(event.target.value)} /></Field>
        <Field label={t('ravelryClientSecret')} hint={saved.secret_set ? t('ravelryClientSecretSaved') : undefined}>
          <input name="ravelry_client_secret" type="password" autoComplete="new-password" spellCheck={false} maxLength={2048} value={secret} onChange={event => setSecret(event.target.value)} /></Field>
        <Field label={t('ravelryServerAddress')} hint={t('ravelryServerAddressHint')}>
          <input name="ravelry_origin" type="url" inputMode="url" autoComplete="off" spellCheck={false} maxLength={300} placeholder="https://stitch.example.com" value={origin} onChange={event => setOrigin(event.target.value)} /></Field>
        {!origin && saved.suggested_origin && <p><button type="button" className="project-button" onClick={() => setOrigin(saved.suggested_origin)}>{fill(t('ravelryUseAddress'), { address: saved.suggested_origin })}</button></p>}
        {saved.callback && <div className="ravelry-callback">
          <p>{t('ravelryCallbackIntro')}</p>
          <p><code data-ravelry-callback>{saved.callback}</code></p>
          <CopyAddress text={saved.callback} />
        </div>}
        <div className="household-actions">
          <button type="submit" className="project-button project-button--main" disabled={!dirty}>{t(busy ? 'saving' : 'saveChanges')}</button>
          {set && !confirming && <button type="button" className="project-button" disabled={dirty} onClick={() => setConfirming('remove')}>{t('ravelryAccountsRemove')}</button>}
        </div>
        {confirming && <div role="group" aria-label={t(confirming === 'remove' ? 'ravelryAccountsRemove' : 'saveChanges')} className="ravelry-remove">
          <p>{confirming === 'remove' ? t('ravelryAccountsRemoveConfirm') : fill(t('ravelryAccountsReplaceConfirm'), { n: saved.connected_members })}</p>
          <div className="household-actions">
            <button type="button" className="project-button" onClick={() => void run(confirming)}>{t(confirming === 'remove' ? 'ravelryAccountsRemove' : 'ravelryAccountsReplace')}</button>
            <button type="button" className="project-button" onClick={() => setConfirming(null)}>{t('cancel')}</button>
          </div>
        </div>}
      </fieldset>
    </form> : !error && <p>{t('loading')}</p>}
    {error && <p role="alert" className="project-error">{error}</p>}
    {notice && <p role="status" className="status-success">{notice}</p>}
  </section>;
}
