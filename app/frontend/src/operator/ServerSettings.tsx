import { useEffect, useState } from 'react';
import { useApp } from '../projects/app.ts';
import { ApiError, request } from '../projects/api.ts';
import { Field } from '../stash/parts.tsx';
import RavelrySettings from '../ravelry/RavelrySettings.tsx';
import RavelryAccounts from '../ravelry/RavelryAccounts.tsx';

interface Settings {
  revision: number; ai_enabled: boolean; timezone: string; trusted_proxies: string; allowed_origins: string;
  timezones: string[]; local_time: string;
}
type Form = Pick<Settings, 'ai_enabled' | 'timezone' | 'trusted_proxies' | 'allowed_origins'>;
const formOf = ({ ai_enabled, timezone, trusted_proxies, allowed_origins }: Settings): Form => ({ ai_enabled, timezone, trusted_proxies, allowed_origins });

export default function ServerSettings({ onAISetup }: { onAISetup: () => void }) {
  const { t, refreshBranding } = useApp();
  const [saved, setSaved] = useState<Settings | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [done, setDone] = useState(false);
  const show = (value: Settings) => { setSaved(value); setForm(formOf(value)); };
  const load = () => { setError(''); request<Settings>('GET', '/admin/server-settings').then(show, () => setError(t('serverLoadFailed'))); };
  useEffect(load, []);
  if (!saved || !form) return <section className="settings-section"><h3>{t('serverSettings')}</h3>
    {error ? <p role="alert">{error} <button className="project-button" onClick={load}>{t('saveRetryNow')}</button></p> : <p>{t('loading')}</p>}</section>;
  const change = <K extends keyof Form>(key: K, value: Form[K]) => { setForm({ ...form, [key]: value }); setDone(false); };
  const dirty = JSON.stringify(form) !== JSON.stringify(formOf(saved));
  const save = async () => {
    setBusy(true); setError(''); setDone(false);
    try {
      show(await request<Settings>('PUT', '/admin/server-settings', { revision: saved.revision, ...form }));
      await refreshBranding(); setDone(true);
    } catch (problem) {
      if (problem instanceof ApiError && problem.code === 'server_settings_stale' && problem.current) {
        show(problem.current as Settings); setError(t('serverStale'));
      } else setError(t(problem instanceof ApiError && problem.code === 'server_setting_invalid' ? 'serverInvalid' : 'serverSaveFailed'));
    } finally { setBusy(false); }
  };
  return <><section className="settings-section" data-server-settings>
    <h3 className="section-heading">{t('serverSettings')}</h3>
    <p className="settings-row-sub">{t('serverSettingsIntro')}</p>
    <form onSubmit={event => { event.preventDefault(); if (!busy && dirty) void save(); }}>
      <fieldset disabled={busy} style={{ border: 0, padding: 0, minWidth: 0 }}>
        <label className="access-choice"><input type="checkbox" name="server_ai_enabled" checked={form.ai_enabled} onChange={event => change('ai_enabled', event.target.checked)} />
          <span><strong>{t('serverAi')}</strong><small>{t('serverAiHint')}</small></span></label>
        <p><button type="button" className="project-button" disabled={dirty} onClick={onAISetup}>{t('serverAiSetup')}</button>
          {dirty && <small className="project-hint"> {t('serverAiSaveFirst')}</small>}</p>
        <Field label={t('serverTimezone')} hint={t('serverTimezoneHint')}>
          <input name="server_timezone" list="server-timezones" value={form.timezone} onChange={event => change('timezone', event.target.value)} maxLength={100} required />
          <datalist id="server-timezones">{saved.timezones.map(zone => <option key={zone} value={zone} />)}</datalist>
        </Field>
        <p><button type="button" className="project-button" onClick={() => change('timezone', Intl.DateTimeFormat().resolvedOptions().timeZone)}>{t('serverUseMyTimezone')}</button></p>
        <details><summary>{t('serverNetwork')}</summary>
          <p className="project-hint">{t('serverNetworkHint')}</p>
          <Field label={t('serverProxies')} hint={t('serverProxiesHint')}><textarea name="server_trusted_proxies" value={form.trusted_proxies} onChange={event => change('trusted_proxies', event.target.value)} rows={3} maxLength={4000} /></Field>
          <Field label={t('serverOrigins')} hint={t('serverOriginsHint')}><textarea name="server_allowed_origins" value={form.allowed_origins} onChange={event => change('allowed_origins', event.target.value)} rows={3} maxLength={4000} /></Field>
        </details>
        <p><button type="submit" className="project-button project-button--main" disabled={!dirty}>{t(busy ? 'saving' : 'saveChanges')}</button></p>
      </fieldset>
      {error && <p className="project-error" role="alert">{error}</p>}
      {done && <p className="status-success" role="status">{t('serverSaved')}</p>}
    </form>
  </section><RavelrySettings/><RavelryAccounts/></>;
}
