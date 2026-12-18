/** For administrators: patterns members offered to Community. Approving publishes exactly what was sent, untested; nothing else is ever published. */
import { useCallback, useEffect, useState } from 'react';
import { TriangleAlert } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { ApiError } from '../projects/api.ts';
import { fill, formatDate } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import { Field, FormDialog } from '../stash/parts.tsx';
import { decide, detail, explain, isUnsure, queue, snapshotFile, snapshotNative, type Action, type Reviewed, type State } from './api.ts';
import Snapshot from './Snapshot.tsx';
import './publishing.css';

const STATES: State[] = ['pending', 'changes_requested', 'approved', 'rejected', 'withdrawn'];

function Review({ id, onDecided, onClose }: { id: string; onDecided: () => void; onClose: () => void }) {
  const { t } = useApp();
  const { online } = useStatus();
  const [found, setFound] = useState<Reviewed | null>(null);
  const [feedback, setFeedback] = useState('');
  const [busy, setBusy] = useState(false);
  const [unsure, setUnsure] = useState<Action | null>(null);
  const [error, setError] = useState('');
  useEffect(() => { if (online && !found) detail(id).then(setFound, problem => setError(explain(problem, t, 'publishLoadFailed'))); }, [online, found, id]);

  const act = async (action: Action) => {
    if (!found) return;
    setBusy(true);
    setError('');
    try {
      setFound(await decide(found.id, found.version, found.round, action, feedback.trim()));
      setUnsure(null);
      onDecided();
    } catch (problem) {
      setUnsure(isUnsure(problem) ? action : null);
      if (problem instanceof ApiError && problem.detail.current) setFound(problem.detail.current as Reviewed);   // look at it as it is now
      setError(explain(problem, t));
    }
    setBusy(false);
  };
  const waiting = found?.state === 'pending';
  const button = (action: Action, label: string, main = false) => (
    <button type="button" className={`project-button ${main ? 'project-button--main' : ''}`} data-decide={action}
      disabled={busy || !online || (action !== 'approve' && !feedback.trim()) || (action === 'approve' && (!found?.contributor_active || found?.target_current === false))}
      onClick={() => void act(action)}>{unsure === action ? t('saveRetryNow') : t(label)}</button>
  );
  return (
    <FormDialog title={found?.title || t('publishQueue')} t={t} wide busy={busy} error={error} onClose={onClose}
      footer={waiting && <>{button('reject', 'publishReject')}{button('request_changes', 'publishRequestChanges')}{button('approve', 'publishApprove', true)}</>}>
      {!found ? (!error && <p role="status">{t('loading')}</p>) : <>
        <p><span className="project-badge">{t(`publishState_${found.state}`)}</span> {fill(t('publishRound'), { round: found.round })}
          {found.update_of && <> · {t('publishIsUpdate')}</>}</p>
        {!found.contributor_active && <p className="project-note"><TriangleAlert size={18} aria-hidden="true" /> <span>{t('publishContributorInactive')}</span></p>}
        {found.target_current === false && <p className="project-note" data-target-changed><TriangleAlert size={18} aria-hidden="true" /> <span>{t('publishTargetChanged')}</span></p>}
        {found.earlier?.filter(round => round.feedback).map(round => (
          <div key={round.number} className="project-hint"><strong>{fill(t('publishFeedback'), { round: round.number })}</strong>
            <p className="publish-feedback">{round.feedback}</p></div>
        ))}
        {found.shown ? <Snapshot shown={found.shown} file={position => snapshotFile(found.id, found.round, position, true)} native={snapshotNative(found.id, found.round, true)} /> : <p className="project-hint">{t('publishPurged')}</p>}
        {waiting && <>
          <p className="project-hint">{t('publishApproveHint')}</p>
          <Field label={t('publishFeedbackField')} hint={t('publishFeedbackHint')}>
            <textarea rows={3} maxLength={2000} value={feedback} data-feedback-field onChange={event => setFeedback(event.target.value)} />
          </Field>
        </>}
      </>}
    </FormDialog>
  );
}

export default function Queue() {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [state, setState] = useState<State>('pending');
  const [found, setFound] = useState<Reviewed[] | null>(null);
  const [failed, setFailed] = useState('');
  const [open, setOpen] = useState<string | null>(null);
  const load = useCallback(() => {
    queue(state).then(answer => { setFound(answer.submissions); setFailed(''); }, problem => setFailed(explain(problem, t, 'publishLoadFailed')));
  }, [state, language]);
  useEffect(() => { if (online) { setFound(null); load(); } }, [online, load]);
  return (
    <div className="publish-queue" data-queue>
      <div className="publish-tabs" role="group" aria-label={t('publishQueue')}>
        {STATES.map(value => (
          <button key={value} type="button" className={`project-button ${value === state ? 'project-button--main' : ''}`} aria-pressed={value === state}
            onClick={() => setState(value)}>{t(`publishState_${value}`)}</button>
        ))}
      </div>
      {failed && <p className="project-error" role="alert">{failed} <button type="button" onClick={load} disabled={!online}>{t('saveRetryNow')}</button></p>}
      {!found && !failed && <p role="status">{t('loading')}</p>}
      {found?.length === 0 && <p>{t('publishQueueEmpty')}</p>}
      <ul className="publish-list">
        {found?.map(item => (
          <li key={item.id} data-reviewed={item.state}>
            <div className="publish-row">
              <button type="button" className="publish-open" onClick={() => setOpen(item.id)}><strong>{item.title || t('publishForgotten')}</strong></button>
              <span className="project-hint">{formatDate(item.updated_at, language)}{item.update_of && <> · {t('publishIsUpdate')}</>}</span>
            </div>
          </li>
        ))}
      </ul>
      {open && <Review key={open} id={open} onDecided={load} onClose={() => setOpen(null)} />}
    </div>
  );
}
