import { useEffect, useState, useSyncExternalStore } from 'react';
import { useApp } from '../projects/app.ts';
import { request } from '../projects/api.ts';
import { isCurrent } from '../offline/visit.ts';
import { fill } from '../projects/text.ts';
import { outcomeGood, outcomeKey, type Connection } from './connection.ts';
import { connectionError } from './errors.ts';
import { returned } from './returned.ts';
import { allowPdfDownloads } from './Library.tsx';
import './ravelry.css';

type Step = 'connect' | 'check' | 'disconnect' | 'pdf' | 'pdfRemove';

const since = (value: string, language: string) => {
  try { return new Intl.DateTimeFormat(language, { dateStyle: 'medium' }).format(new Date(value)); } catch { return value.slice(0, 10); }
};

/** My Account → Connections → Ravelry. Signing in happens on Ravelry's own page: no Ravelry password is typed here. */
export default function RavelryConnection() {
  const { t, language, visit } = useApp();
  const [shown, setShown] = useState<Connection | null>(null);
  const [busy, setBusy] = useState<Step | null>(null), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const [leaving, setLeaving] = useState(false);
  const [outcome, setOutcome] = useState('');
  const came = useSyncExternalStore(returned.subscribe, returned.get).code;
  useEffect(() => { if (came) { setOutcome(came); returned.set({ code: '' }); } }, [came]);
  useEffect(() => {
    let active = true;
    request<Connection>('GET', '/integrations/ravelry/connection').then(value => { if (active) setShown(value); }, problem => { if (active) setError(connectionError(t, problem)); });
    return () => { active = false; };
  }, [visit]);   // the answer from Ravelry comes with a fresh page, so this already reads the connection it made
  const run = async (step: Step) => {
    setBusy(step); setError(''); setNotice(''); setOutcome('');
    try {
      if (step === 'pdf') { await allowPdfDownloads(); return; }   // ST-169: Ravelry sends the browser back here
      if (step === 'pdfRemove') {
        const result = await request<Connection>('DELETE', '/integrations/ravelry/connection/pdf');
        if (isCurrent(visit)) { setShown(result); setNotice(t('ravelryPdfRemoved')); setBusy(null); }
        return;
      }
      if (step === 'connect') {
        const { address } = await request<{ address: string }>('POST', '/integrations/ravelry/connect');
        if (!address.startsWith('https://auth.ravelry.com/')) throw new Error('not Ravelry');
        window.location.assign(address);   // Ravelry sends the browser back here
        return;
      }
      const result = step === 'check' ? await request<Connection>('POST', '/integrations/ravelry/connection/check')
        : await request<Connection>('DELETE', '/integrations/ravelry/connection');
      if (isCurrent(visit)) { setShown(result); setLeaving(false); setNotice(t(step === 'check' ? 'ravelryChecked' : 'ravelryDisconnected')); }
    } catch (problem) {
      if (isCurrent(visit)) {
        setError(connectionError(t, problem)); setLeaving(false);
        request<Connection>('GET', '/integrations/ravelry/connection').then(value => { if (isCurrent(visit)) setShown(value); }, () => undefined);
      }
    }
    if (isCurrent(visit)) setBusy(null);
  };
  const key = outcomeKey(outcome);
  const linked = shown && (shown.connected || shown.reconnect);
  return <section className="settings-section" data-ravelry-connection>
    <h3 className="section-heading">{t('ravelryConnectionTitle')}</h3>
    {key && <p role={outcomeGood(outcome) ? 'status' : 'alert'} className={outcomeGood(outcome) ? 'status-success' : 'project-error'} data-ravelry-outcome={outcome}>{t(key)}</p>}
    {!shown ? !error && <p>{t('loading')}</p>
      : shown.read_only ? <p className="project-hint" data-ravelry-state="preview">{t(linked ? 'ravelryPreviewConnected' : 'ravelryPreviewNotConnected')}</p>
      : !shown.available && !linked ? <p className="project-hint" data-ravelry-state="unavailable">{t('ravelryAccountsMissing')}</p>
      : <>
        {shown.connected ? <p data-ravelry-state="connected"><strong>{fill(t('ravelryConnectedAs'), { name: shown.ravelry_username })}</strong>
          {shown.connected_at && <small className="settings-row-sub"> {fill(t('ravelryConnectedSince'), { date: since(shown.connected_at, language) })}</small>}</p>
          : shown.reconnect ? <p role="alert" className="project-error" data-ravelry-state="reconnect">{fill(t('ravelryReconnectAs'), { name: shown.ravelry_username })}</p>
          : <p className="project-hint" data-ravelry-state="none">{t('ravelryConnectIntro')}</p>}
        {!shown.connected && <p className="settings-row-sub">{t('ravelryConnectHow')}</p>}
        <div className="household-actions">
          {!shown.connected && shown.available && <button type="button" className="project-button project-button--main" disabled={!!busy}
            onClick={() => void run('connect')}>{t(busy === 'connect' ? 'ravelryOpening' : shown.reconnect ? 'ravelryReconnect' : 'ravelryConnect')}</button>}
          {shown.connected && <button type="button" className="project-button" disabled={!!busy} onClick={() => void run('check')}>{t(busy === 'check' ? 'ravelryChecking' : 'ravelryCheck')}</button>}
          {linked && !leaving && <button type="button" className="project-button" disabled={!!busy} onClick={() => setLeaving(true)}>{t('ravelryDisconnect')}</button>}
        </div>
        {shown.connected && shown.pdf && <div className="ravelry-pdf-line" data-ravelry-pdf={shown.pdf.connected ? 'allowed' : shown.pdf.reconnect ? 'renew' : 'none'}>
          <p className={shown.pdf.reconnect && !shown.pdf.connected ? 'project-error' : 'settings-row-sub'} role={shown.pdf.reconnect && !shown.pdf.connected ? 'alert' : undefined}>
            {t(shown.pdf.connected ? 'ravelryPdfAllowed' : shown.pdf.reconnect ? 'ravelryPdfRenewIntro' : 'ravelryPdfIntro')}</p>
          <div className="household-actions">
            {!shown.pdf.connected && <button type="button" className="project-button" disabled={!!busy} onClick={() => void run('pdf')}>
              {t(busy === 'pdf' ? 'ravelryOpening' : shown.pdf.reconnect ? 'ravelryPdfRenew' : 'ravelryPdfAllow')}</button>}
            {(shown.pdf.connected || shown.pdf.reconnect) && <button type="button" className="project-button" disabled={!!busy} onClick={() => void run('pdfRemove')}>
              {t('ravelryPdfRemove')}</button>}
          </div>
        </div>}
        {leaving && <div role="group" aria-label={t('ravelryDisconnect')} className="ravelry-remove">
          <p>{t('ravelryDisconnectConfirm')}</p>
          <div className="household-actions">
            <button type="button" className="project-button" disabled={!!busy} onClick={() => void run('disconnect')}>{t('ravelryDisconnect')}</button>
            <button type="button" className="project-button" onClick={() => setLeaving(false)}>{t('cancel')}</button>
          </div>
        </div>}
      </>}
    {error && <p role="alert" className="project-error">{error}</p>}
    {notice && <p role="status" className="status-success">{notice}</p>}
  </section>;
}
