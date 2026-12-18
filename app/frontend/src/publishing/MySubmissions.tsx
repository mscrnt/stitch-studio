/** What one has offered to Community: its state, what reviewers said, and what one can still do with it. Nobody else sees any of it. */
import { useCallback, useEffect, useState } from 'react';
import { Download } from 'lucide-react';
import { useQuestions } from '../components/dialog.tsx';
import { useApp } from '../projects/app.ts';
import { fill, formatDate } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import { FormDialog } from '../stash/parts.tsx';
import {
  contributed, EXPORT_ADDRESS, explain, forget, mine, mineOne, snapshotFile, snapshotNative, withdraw, withdrawEntry, type Contributed, type Submission,
} from './api.ts';
import Snapshot from './Snapshot.tsx';
import SubmitDialog from './SubmitDialog.tsx';

function Detail({ id, onChanged, onClose, onAgain }: { id: string; onChanged: () => void; onClose: () => void; onAgain: (submission: Submission) => void }) {
  const { t, language } = useApp();
  const { online } = useStatus();
  const { ask } = useQuestions();
  const [found, setFound] = useState<Submission | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const load = useCallback(() => mineOne(id).then(setFound, problem => setError(explain(problem, t, 'publishLoadFailed'))), [id]);
  useEffect(() => { if (online) void load(); }, [online, load]);

  const act = async (question: string, run: () => Promise<unknown>) => {
    if (!(await ask({ text: t(question), confirm: t('publishYes'), danger: true }))) return;
    setBusy(true);
    setError('');
    try { await run(); onChanged(); await load(); } catch (problem) { setError(explain(problem, t)); }
    setBusy(false);
  };
  const open = found && ['pending', 'changes_requested'].includes(found.state);
  const closed = found && !open && !found.purged;
  return (
    <FormDialog title={found?.title || t('publishMine')} t={t} wide busy={busy} error={error} onClose={onClose}
      footer={found && <>
        {found.state === 'changes_requested' && found.has_pattern && <button type="button" className="project-button" data-again onClick={() => onAgain(found)}>{t('publishSendAgain')}</button>}
        {open && <button type="button" className="project-button" data-withdraw disabled={!online} onClick={() => void act('publishWithdrawAsk', () => withdraw(found.id, found.version))}>{t('publishWithdraw')}</button>}
        {closed && <button type="button" className="project-button" data-forget disabled={!online} onClick={() => void act('publishForgetAsk', () => forget(found.id))}>{t('publishForget')}</button>}
      </>}>
      {!found ? (!error && <p role="status">{t('loading')}</p>) : <>
        <p><span className="project-badge">{t(`publishState_${found.state}`)}</span> {fill(t('publishRound'), { round: found.round })}</p>
        {found.purged ? <p className="project-hint">{t('publishPurged')}</p>
          : found.purge_after && <p className="project-hint">{fill(t('publishKeptUntil'), { date: formatDate(found.purge_after, language) })}</p>}
        {found.state === 'approved' && found.entry_id && <p className="project-note">{fill(t('publishApproved'), { version: found.entry_version ?? 1 })}</p>}
        {found.rounds.filter(round => round.feedback).map(round => (
          <div key={round.number} className="project-note" data-feedback={round.number}>
            <p><strong>{fill(t('publishFeedback'), { round: round.number })}</strong>{round.outcome && <> · {t(`publishOutcome_${round.outcome}`)}</>}</p>
            <p className="publish-feedback">{round.feedback}</p>
          </div>
        ))}
        {found.shown && <Snapshot shown={found.shown} file={position => snapshotFile(found.id, found.round, position)} native={snapshotNative(found.id, found.round)} />}
      </>}
    </FormDialog>
  );
}

export default function MySubmissions() {
  const { t, language } = useApp();
  const { online } = useStatus();
  const { ask } = useQuestions();
  const [submissions, setSubmissions] = useState<Submission[] | null>(null);
  const [entries, setEntries] = useState<Contributed[]>([]);
  const [days, setDays] = useState(90);
  const [failed, setFailed] = useState('');
  const [open, setOpen] = useState<string | null>(null);
  const [again, setAgain] = useState<Submission | null>(null);
  const load = useCallback(() => {
    mine().then(answer => { setSubmissions(answer.submissions); setDays(answer.days); setFailed(''); }, problem => setFailed(explain(problem, t, 'publishLoadFailed')));
    contributed().then(setEntries, () => undefined);
  }, [language]);
  useEffect(() => { if (online) load(); }, [online, load]);

  const leave = async (entry: Contributed) => {
    if (!(await ask({ text: fill(t('publishEntryWithdrawAsk'), { title: entry.title }), confirm: t('publishEntryWithdraw'), danger: true }))) return;
    try { await withdrawEntry(entry.id); load(); } catch (problem) { setFailed(explain(problem, t)); }
  };
  return (
    <div className="publish-mine" data-my-submissions>
      <p className="project-hint">{fill(t('publishMineIntro'), { days })}</p>
      <p><a className="project-button" href={EXPORT_ADDRESS} download data-publish-export><Download size={16} aria-hidden="true" /> {t('publishExport')}</a></p>
      {failed && <p className="project-error" role="alert">{failed} <button type="button" onClick={load} disabled={!online}>{t('saveRetryNow')}</button></p>}
      {!submissions && !failed && <p role="status">{t('loading')}</p>}
      {submissions?.length === 0 && <p>{t('publishNone')}</p>}
      <ul className="publish-list">
        {submissions?.map(item => (
          <li key={item.id} data-submission={item.state}>
            <div className="publish-row">
              <button type="button" className="publish-open" onClick={() => setOpen(item.id)}><strong>{item.title || t('publishForgotten')}</strong></button>
              <span className="project-badge">{t(`publishState_${item.state}`)}</span>
            </div>
            <span className="project-hint">{formatDate(item.updated_at, language)}{item.update_of && <> · {t('publishIsUpdate')}</>}</span>
          </li>
        ))}
      </ul>
      {entries.length > 0 && (
        <section className="publish-section" data-my-entries>
          <h2>{t('publishMyEntries')}</h2>
          <ul className="publish-list">
            {entries.map(entry => (
              <li key={entry.id}>
                <div className="publish-row">
                  <strong>{entry.title}</strong>
                  <span className="project-badge">{t(entry.withdrawn ? 'publishEntryWithdrawn' : entry.offered ? 'publishEntryOffered' : 'publishEntryNotOffered')}</span>
                </div>
                {!entry.withdrawn && entry.offered && <div className="publish-actions">
                  <button type="button" className="project-button" disabled={!online} onClick={() => void leave(entry)}>{t('publishEntryWithdraw')}</button>
                </div>}
              </li>
            ))}
          </ul>
          <p className="project-hint">{t('publishEntryHint')}</p>
        </section>
      )}
      {open && !again && <Detail key={open} id={open} onChanged={load} onClose={() => setOpen(null)} onAgain={setAgain} />}
      {again?.recipe_id && <SubmitDialog recipe={again.recipe_id} title={again.title} again={{ id: again.id, version: again.version }}
        onClose={() => { setAgain(null); setOpen(null); load(); }} />}
    </div>
  );
}

