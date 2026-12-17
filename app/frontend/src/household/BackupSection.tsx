/** Settings, Backups: make, schedule, download and check copies of everything. Only administrators get here. */
import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { CheckCircle, Download, HardDriveDownload, ShieldCheck, TriangleAlert } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { getLanguageLocale } from '../utils/translations.js';
import {
  backupUrl, checkBackup, checkBackupFile, configureBackups, getBackups, problemText, size, startBackup, when, type Backups, type Lost, type Preview, type Run,
} from './api.ts';
import './household.css';

function Problems({ count, problems }: { count: number; problems: Lost[] }) {
  const { t } = useApp();
  if (!count) return null;
  return (
    <details className="backup-problems">
      <summary>{fill(t('backupLost'), { n: count })}</summary>
      <p>{t('backupLostText')}</p>
      <ul>{problems.map(item => <li key={item.path + item.problem}><code>{item.path}</code> {t(`backupLost_${item.problem}`)}: {item.count}</li>)}</ul>
    </details>
  );
}

function Contents({ included, excluded }: { included: string[]; excluded: string[] }) {
  const { t } = useApp();
  return (
    <details>
      <summary>{t('backupContents')}</summary>
      <h5>{t('backupIncluded')}</h5>
      <ul>{included.map(item => <li key={item}>{t(`backupHas_${item}`)}</li>)}</ul>
      <h5>{t('backupExcluded')}</h5>
      <ul>{excluded.map(item => <li key={item}>{t(`backupNot_${item}`)}</li>)}</ul>
    </details>
  );
}

function Checked({ preview }: { preview: Preview }) {
  const { t, language } = useApp();
  const locale = getLanguageLocale(language);
  const facts: [string, ReactNode][] = [
    ['backupFrom', when(preview.captured_at, locale)], ['backupSize', size(preview.size, locale)], ['backupFiles', preview.files.toLocaleString(locale)], ['backupAccounts', preview.accounts],
    ['backupAdmins', preview.administrators], ['backupPatterns', preview.patterns], ['backupProjects', preview.projects], ['backupYarns', preview.yarns], ['backupStock', preview.stock_items], ['backupSchema', preview.schema_version]];
  return (
    <div className="backup-preview" role="status">
      <p className="backup-good"><CheckCircle size={18} /> {t('backupCheckedGood')}</p>
      <dl>{facts.map(([name, value]) => <div key={name}><dt>{t(name)}</dt><dd>{value}</dd></div>)}</dl>
      <Problems count={preview.problem_count} problems={preview.problems} />
    </div>
  );
}

export default function BackupSection() {
  const { t, language } = useApp();
  const locale = getLanguageLocale(language);
  const id = useId();
  const [state, setState] = useState<Backups | null>(null);
  const [error, setError] = useState('');
  const [days, setDays] = useState('');
  const [saved, setSaved] = useState(false);
  const [checking, setChecking] = useState('');   // the id of a backup, or 'file'
  const [checked, setChecked] = useState<{ which: string; preview?: Preview; error?: string } | null>(null);
  const sending = useRef<AbortController | null>(null);

  const load = useCallback(async () => {
    try {
      const found = await getBackups();
      setState(found);
      setDays(before => before || String(found.keep_days));
      setError('');
    } catch (problem) { setError(problemText(t, problem)); }
  }, [language]);
  useEffect(() => { void load(); }, [load]);
  const running = state?.running ?? false;
  useEffect(() => {
    if (!running) return undefined;
    const timer = setInterval(() => void load(), 2000);
    return () => clearInterval(timer);
  }, [running, load]);
  useEffect(() => () => sending.current?.abort(), []);   // somebody who leaves the page no longer waits for it

  const act = async (work: () => Promise<unknown>) => {
    setError('');
    setSaved(false);
    try { await work(); await load(); return true; } catch (problem) { await load(); setError(problemText(t, problem)); return false; }
  };
  const save = async (change: Parameters<typeof configureBackups>[0]) => { if (await act(() => configureBackups(change))) setSaved(true); };
  const check = async (which: string, work: () => Promise<Preview>, control: AbortController | null = null) => {
    sending.current = control;
    setChecking(which);
    setChecked(null);
    try { setChecked({ which, preview: await work() }); } catch (problem) {
      if (!control?.signal.aborted) setChecked({ which, error: problemText(t, problem) });
    }
    setChecking('');
  };
  const checkFile = (file?: File) => {
    if (!file) return;
    const control = new AbortController();
    void check('file', () => checkBackupFile(file, control.signal), control);
  };
  const answer = (which: string) => checked?.which === which && (
    checked.preview ? <Checked preview={checked.preview} /> : <p className="project-error" role="alert">{checked.error}</p>);

  const wanted = Number(days);
  const usable = /^\d{1,4}$/.test(days) && wanted >= 1 && wanted <= 3650;
  const row = (run: Run) => (
    <li key={run.id}>
      <div className="household-who">
        <strong>{when(run.captured_at ?? run.started_at, locale)}</strong>
        <span className={`project-badge ${run.status === 'succeeded' ? 'project-badge--active' : ''}`}>{t(`backupStatus_${run.status}`)}</span>
        <small>{[t(`backupKind_${run.kind}`), run.size > 0 && size(run.size, locale), run.removed && t('backupRemoved'),
          !run.available && !run.removed && ['succeeded', 'incomplete'].includes(run.status) && t('backupGone')].filter(Boolean).join(' · ')}</small>
      </div>
      {run.status === 'failed' && <p className="project-error">{t(`backupFailed_${run.problem}`)}</p>}
      <Problems count={run.problem_count} problems={run.problems} />
      {run.available && (
        <div className="household-actions">
          <a className="project-button" href={backupUrl(run.id)} download={run.file_name}><Download size={16} />{t('backupDownload')}</a>
          <button type="button" className="project-button" disabled={checking !== ''} onClick={() => void check(run.id, () => checkBackup(run.id))}>
            <ShieldCheck size={16} />{t(checking === run.id ? 'backupChecking' : 'backupCheck')}</button>
        </div>
      )}
      {answer(run.id)}
    </li>
  );
  return (
    <div className="settings-section backup-section">
      <h3 className="section-heading">{t('backups')}</h3>
      <p className="settings-row-sub">{t('backupIntro')}</p>
      {error && <p className="project-error" role="alert">{error}</p>}
      {!state && !error && <p className="loading-text">{t('loading')}</p>}
      {state && <>
        <div className="backup-now">
          <p role="status">
            {running ? <><HardDriveDownload size={18} /> {t('backupRunning')}</>
              : state.last_success ? <><CheckCircle size={18} /> {fill(t('backupLast'), { time: when(state.last_success.captured_at!, locale), size: size(state.last_success.size, locale) })}</>
                : <><TriangleAlert size={18} /> {t('backupNone')}</>}
          </p>
          <button type="button" className="project-button project-button--main" disabled={running} onClick={() => void act(startBackup)}>{t(running ? 'backupWorking' : 'backupNow')}</button>
        </div>
        <p className="project-hint">{t('backupElsewhere')}</p>

        <h4 className="subsection-heading">{t('backupSchedule')}</h4>
        <div className="backup-settings">
          <label className="project-field"><span>{t('backupEvery')}</span>
            <select value={state.schedule} onChange={event => void save({ schedule: event.target.value as Backups['schedule'] })}>
              {(['off', 'daily', 'weekly'] as const).map(choice => <option key={choice} value={choice}>{t(`backupEvery_${choice}`)}</option>)}
            </select>
          </label>
          <form onSubmit={event => { event.preventDefault(); if (usable) void save({ keep_days: wanted }); }}>
            <label className="project-field" htmlFor={`${id}-days`}><span>{t('backupKeep')}</span></label>
            <input id={`${id}-days`} inputMode="numeric" maxLength={4} value={days} aria-invalid={!usable} onChange={event => setDays(event.target.value.trim())} />
            <button type="submit" className="project-button" disabled={!usable || wanted === state.keep_days}>{t('save')}</button>
          </form>
        </div>
        <p className="project-hint">{t('backupKeepHint')}{state.next_at && !running && ` ${fill(t('backupNext'), { time: when(state.next_at, locale) })}`}</p>
        {saved && <p className="status-success" role="status">{t('saved')}</p>}

        <h4 className="subsection-heading">{t('backupList')}</h4>
        {state.runs.length ? <ul className="household-list">{state.runs.map(row)}</ul> : <p className="project-hint">{t('backupListEmpty')}</p>}

        <h4 className="subsection-heading">{t('backupCheckFile')}</h4>
        <p className="settings-row-sub">{t('backupCheckFileText')}</p>
        <label className="project-field"><span>{t('backupChoose')}</span>
          <input type="file" accept=".zip,application/zip" disabled={checking !== ''} onChange={event => { checkFile(event.target.files?.[0]); event.target.value = ''; }} /></label>
        {checking === 'file' && <p role="status">{t('backupChecking')} <button type="button" className="project-button" onClick={() => sending.current?.abort()}>{t('cancel')}</button></p>}
        {answer('file')}

        <h4 className="subsection-heading">{t('backupRestore')}</h4>
        <p className="settings-row-sub">{t('backupRestoreText')}</p>
        <Contents included={state.included} excluded={state.excluded} />
      </>}
    </div>
  );
}
