/** For administrators: reports, what each one kept, and a decision about it; and what is hidden now. Who reported is not shown.
 * Every answer and every file is checked by the server again; nothing of it is kept in this browser. */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { ApiError } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import { FormDialog } from '../stash/parts.tsx';
import { when } from '../social/parts.tsx';
import {
  decide, detail as loadDetail, explain, fileAddress, holds as listHolds, lift, NOTE, purge, queue, type Action, type Detail, type Hold, type Listed,
} from './api.ts';
import './moderation.css';

/** The evidence as it was kept: names of fields where they are known, the words as they were. */
function Evidence({ value }: { value: unknown }): ReactNode {
  const { t, language } = useApp();
  if (value === null || value === undefined || value === '') return <span className="project-hint">?</span>;
  if (typeof value === 'boolean') return t(value ? 'reportYes' : 'reportNo');
  if (Array.isArray(value)) return value.length ? <ol className="report-evidence-list">{value.map((item, index) => <li key={index}><Evidence value={item} /></li>)}</ol> : <span className="project-hint">?</span>;
  if (typeof value === 'object') {
    return (
      <dl className="report-evidence">
        {Object.entries(value as Record<string, unknown>).map(([key, item]) => {
          const label = t(`reportField_${key}`);
          return <div key={key}><dt>{label === `reportField_${key}` ? key : label}</dt><dd><Evidence value={item} /></dd></div>;
        })}
      </dl>
    );
  }
  if (typeof value === 'string' && /^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(value)) return when(value, language);
  return <span className="social-body">{String(value)}</span>;
}

function Review({ id, onChanged, onClose }: { id: string; onChanged: () => void; onClose: () => void }) {
  const { t, language } = useApp();
  const [shown, setShown] = useState<Detail | null>(null);
  const [action, setAction] = useState<Action | ''>('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [forgetting, setForgetting] = useState(false);
  useEffect(() => { loadDetail(id).then(setShown, problem => setError(explain(problem, t, 'socialLoadFailed'))); }, [id]);
  const submit = async () => {
    if (!shown || !action) return;
    setBusy(true);
    setError('');
    try {
      setShown(await decide(shown.id, { report_version: shown.version, subject_version: shown.subject_version, action, reason: reason.trim() }));
      setAction('');
      setReason('');   // decided and kept: nothing is left unsaved
      onChanged();
    } catch (problem) {
      const current = problem instanceof ApiError ? problem.current as Detail | undefined : undefined;
      if (current) { setShown(current); setAction(''); }   // what it is now; decide again from there
      setError(explain(problem, t));
    }
    setBusy(false);
  };
  const forget = async () => {
    if (!shown) return;
    setBusy(true);
    try { await purge(shown.id); onChanged(); onClose(); } catch (problem) { setError(explain(problem, t)); }
    setBusy(false);
  };
  const open = shown?.state === 'open';
  const allowed = (value: Action) => value === 'dismiss' || shown?.source_now === 'same';
  if (forgetting && shown) {
    return (
      <FormDialog title={t('reviewPurge')} action={t('reviewPurgeDo')} t={t} busy={busy} error={error} onSubmit={() => void forget()} onClose={() => setForgetting(false)}>
        <p data-confirm-purge>{t('reviewPurgeText')}</p>
      </FormDialog>
    );
  }
  return (
    <FormDialog title={shown ? `${t(`reportKind_${shown.kind}`)} · ${when(shown.created_at, language)}` : t('reviewTitle')} t={t} wide busy={busy} error={error}
      action={open ? t('reviewDecide') : undefined} onSubmit={open ? () => void submit() : undefined} dirty={Boolean(action || reason.trim())}
      disabled={!action || !reason.trim() || !allowed(action)} onClose={onClose}
      footer={shown && !open ? <button type="button" className="project-button" onClick={() => setForgetting(true)} data-purge>{t('reviewPurge')}</button> : undefined}>
      {!shown ? (!error && <p role="status">{t('loading')}</p>) : <div className="report-review" data-review={shown.id} data-source-now={shown.source_now}>
        <p className="project-note" data-source-state>{t(`reviewSource_${shown.source_now}`)}</p>
        <h3>{t('reviewReason')}</h3>
        <p className="social-body" data-review-reason>{shown.reason}</p>
        <h3>{t('reviewEvidence')}</h3>
        <p className="project-hint">{t('reviewEvidenceText')}</p>
        <Evidence value={shown.evidence} />
        {shown.files.length > 0 && <ul className="report-files" data-review-files>{shown.files.map(file => (
          <li key={file.position}>
            {file.media_type.startsWith('image/')
              ? <img src={fileAddress(shown.id, file.position)} alt={t(`reviewFile_${file.role}`)} loading="lazy" data-review-file={file.position} />
              : <a href={fileAddress(shown.id, file.position)} download={file.filename || undefined} data-review-file={file.position}>{file.filename || t(`reviewFile_${file.role}`)}</a>}
            <span className="project-hint">{t(`reviewFile_${file.role}`)} · {Math.ceil(file.size / 1024)} KB</span>
          </li>
        ))}</ul>}
        {open ? <>
          <fieldset className="social-choice" data-review-actions>
            <legend>{t('reviewDecision')}</legend>
            {shown.actions.map(value => (
              <label key={value}><input type="radio" name="decision" value={value} checked={action === value} disabled={!allowed(value)} onChange={() => setAction(value)} />
                {' '}{t(`reviewAction_${value === 'hide' ? `hide_${shown.kind}` : value}`)}
                <span className="project-hint" data-effect={value}>{t(`reviewEffect_${value === 'hide' ? `hide_${shown.kind}` : value}`)}</span></label>
            ))}
          </fieldset>
          {shown.source_now !== 'same' && <p className="project-hint" data-only-dismiss>{t('reviewOnlyDismiss')}</p>}
          <label className="project-field"><span>{t('reviewNote')}</span>
            <textarea value={reason} rows={3} maxLength={NOTE} onChange={event => setReason(event.target.value)} data-review-note />
            <span className="project-hint">{t('reviewNoteText')}</span></label>
        </> : <>
          <p className="project-note" data-outcome={shown.outcome}>{t(`reviewOutcome_${shown.outcome}`)}{shown.decided_at && ` · ${when(shown.decided_at, language)}`}</p>
          {shown.note && <p className="social-body" data-review-decision-note>{shown.note}</p>}
          {shown.purge_after && <p className="project-hint">{fill(t('reviewForgottenOn'), { time: when(shown.purge_after, language) })}</p>}
        </>}
      </div>}
    </FormDialog>
  );
}

function Lift({ hold, onDone, onClose }: { hold: Hold; onDone: (holds: Hold[]) => void; onClose: () => void }) {
  const { t } = useApp();
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const submit = async () => {
    setBusy(true);
    setError('');
    try { onDone((await lift(hold.id, reason.trim())).holds); onClose(); } catch (problem) { setError(explain(problem, t)); }
    setBusy(false);
  };
  return (
    <FormDialog title={t('holdLift')} action={t('holdLiftDo')} t={t} busy={busy} error={error} dirty={Boolean(reason.trim())} disabled={!reason.trim()}
      onSubmit={() => void submit()} onClose={onClose}>
      <p data-lift-text>{t(`holdLiftText_${hold.kind}`)}</p>
      <p className="project-hint" data-lift-kept>{t('holdLiftKept')}</p>
      <label className="project-field"><span>{t('reviewNote')}</span>
        <textarea value={reason} rows={3} maxLength={NOTE} onChange={event => setReason(event.target.value)} data-lift-note /></label>
    </FormDialog>
  );
}

export default function ReportsSection() {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [state, setState] = useState<'open' | 'closed'>('open');
  const [listed, setListed] = useState<Listed[] | null>(null);
  const [days, setDays] = useState(90);
  const [hidden, setHidden] = useState<Hold[] | null>(null);
  const [failed, setFailed] = useState('');
  const [open, setOpen] = useState<string | null>(null);
  const [lifting, setLifting] = useState<Hold | null>(null);
  const request = useRef(0);
  const load = useCallback(() => {
    const ticket = ++request.current;
    Promise.all([queue(state), listHolds()]).then(([found, held]) => {
      if (ticket !== request.current) return;
      setListed(found.reports); setDays(found.days); setHidden(held.holds); setFailed('');
    }, problem => { if (ticket === request.current) setFailed(explain(problem, t, 'socialLoadFailed')); });
  }, [state, language]);
  useEffect(() => { if (online) load(); return () => { request.current++; }; }, [online, load]);
  return (
    <div className="settings-section" data-reports-section>
      <h3 className="section-heading">{t('reviewSection')}</h3>
      <p className="settings-row-sub">{fill(t('reviewSectionText'), { days })}</p>
      {!online && <p className="project-hint">{t('socialNeedsConnection')}</p>}
      {failed && <p className="project-error" role="alert">{failed} <button type="button" className="project-button" onClick={load}>{t('saveRetryNow')}</button></p>}
      <div className="shared-tabs" role="tablist">
        {(['open', 'closed'] as const).map(value => (
          <button key={value} type="button" role="tab" aria-selected={state === value} className={`project-button ${state === value ? 'project-button--main' : ''}`}
            data-review-tab={value} onClick={() => setState(value)}>{t(`reviewTab_${value}`)}</button>
        ))}
      </div>
      {listed && (listed.length ? <ul className="shared-list" data-review-list>{listed.map(item => (
        <li key={item.id}>
          <button type="button" className="shared-entry" onClick={() => setOpen(item.id)} disabled={item.purged} data-report-row={item.id}>
            <strong>{t(`reportKind_${item.kind}`)}{item.source_now && ` · ${t(`reviewSourceShort_${item.source_now}`)}`}</strong>
            <span>{when(item.created_at, language)}{item.outcome && ` · ${t(`reviewOutcome_${item.outcome}`)}`}{item.purged && ` · ${t('reviewPurged')}`}</span>
          </button>
        </li>
      ))}</ul> : <p className="project-hint" data-review-empty>{t(`reviewNone_${state}`)}</p>)}
      <h4 className="subsection-heading">{t('holdList')}</h4>
      <p className="settings-row-sub">{t('holdListText')}</p>
      {hidden && (hidden.length ? <ul className="shared-list" data-hold-list>{hidden.map(item => (
        <li key={item.id} className="shared-made" data-hold={item.kind}>
          <div><strong>{t(`holdKind_${item.kind}`)}</strong><span>{when(item.created_at, language)}</span></div>
          <div className="household-actions">
            {item.report_id && <button type="button" className="project-button" onClick={() => setOpen(item.report_id)}>{t('holdReport')}</button>}
            <button type="button" className="project-button" onClick={() => setLifting(item)} data-lift>{t('holdLift')}</button>
          </div>
        </li>
      ))}</ul> : <p className="project-hint" data-no-holds>{t('holdNone')}</p>)}
      {open && <Review key={open} id={open} onChanged={load} onClose={() => setOpen(null)} />}
      {lifting && <Lift hold={lifting} onDone={setHidden} onClose={() => setLifting(null)} />}
    </div>
  );
}
