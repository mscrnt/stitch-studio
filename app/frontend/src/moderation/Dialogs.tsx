/** Reporting something one sees, and blocking somebody. Both say first what they do and what they do not. */
import { useRef, useState } from 'react';
import { Ban, Flag } from 'lucide-react';
import { newId } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { FormDialog } from '../stash/parts.tsx';
import { isUnsure } from '../social/api.ts';
import { block, explain, REASON, sendReport, type ReportKind, type Target } from './api.ts';

/** A report of a post, a comment, a profile or something shared with one. The server keeps what one sees now; nothing is hidden by it. */
export function ReportDialog({ kind, subject, onClose }: { kind: ReportKind; subject: string; onClose: () => void }) {
  const { t } = useApp();
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [unsure, setUnsure] = useState(false);
  const [error, setError] = useState('');
  const [sent, setSent] = useState(false);
  // Unanswered, the same report keeps its id: sending it again makes no second one.
  const pending = useRef<{ op: string; reason: string } | null>(null);
  const submit = async () => {
    const words = reason.trim();
    if (pending.current?.reason !== words) pending.current = { op: newId(), reason: words };
    setBusy(true);
    setError('');
    try {
      await sendReport({ op_id: pending.current.op, kind, subject, reason: words });
      pending.current = null;
      setUnsure(false);
      setSent(true);
    } catch (problem) {
      const unknown = isUnsure(problem);
      setUnsure(unknown);
      if (!unknown) pending.current = null;
      setError(explain(problem, t));
    }
    setBusy(false);
  };
  if (sent) {
    return (
      <FormDialog title={t('reportTitle')} t={t} onClose={onClose}>
        <p role="status" data-report-sent>{t('reportSent')}</p>
        <p className="project-hint">{t('reportWhereMine')}</p>
      </FormDialog>
    );
  }
  return (
    <FormDialog title={t(`reportTitle_${kind}`)} action={t('reportSend')} t={t} wide busy={busy} unsure={unsure} error={error} dirty={Boolean(reason.trim())}
      disabled={!reason.trim()} onSubmit={() => void submit()} onClose={onClose}>
      <div data-report-dialog={kind}>
        <p>{t('reportText')}</p>
        <ul className="social-counts">
          <li>{t(`reportKeeps_${kind}`)}</li>
          <li>{t('reportWhoSees')}</li>
          <li>{t('reportHidesNothing')}</li>
          <li>{t('reportKept')}</li>
        </ul>
        <label className="project-field"><span>{t('reportReason')}</span>
          <textarea value={reason} rows={5} maxLength={REASON} onChange={event => setReason(event.target.value)} data-report-reason />
          <span className="project-hint">{fill(t('socialCharsLeft'), { count: REASON - reason.length })}</span></label>
      </div>
    </FormDialog>
  );
}

/** Blocking somebody, found through what one sees of them. What it changes, both ways, before it is done. */
export function BlockDialog({ target, name, onDone, onClose }: { target: Target; name: string; onDone?: () => void; onClose: () => void }) {
  const { t } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [done, setDone] = useState(false);
  const submit = async () => {
    setBusy(true);
    setError('');
    try { await block(target); setDone(true); onDone?.(); } catch (problem) { setError(explain(problem, t)); }   // asking again is safe
    setBusy(false);
  };
  if (done) {
    return (
      <FormDialog title={t('blockTitle')} t={t} onClose={onClose}>
        <p role="status" data-blocked>{fill(t('blockDone'), { name })}</p>
        <p className="project-hint">{t('blockWhereList')}</p>
      </FormDialog>
    );
  }
  return (
    <FormDialog title={fill(t('blockTitleName'), { name })} action={t('blockDo')} t={t} busy={busy} error={error} onSubmit={() => void submit()} onClose={onClose}>
      <div data-block-dialog>
        <p>{t('blockText')}</p>
        <ul className="social-counts">
          <li>{t('blockHides')}</li>
          <li>{t('blockEnds')}</li>
          <li>{t('blockKeeps')}</li>
          <li>{t('blockGuests')}</li>
          <li>{t('blockUndo')}</li>
        </ul>
      </div>
    </FormDialog>
  );
}

/** The two buttons beside somebody's things. A guest is offered to sign in instead. */
export function SafetyButtons({ report, blocking, guest = false, onSignIn }: {
  report?: () => void; blocking?: () => void; guest?: boolean; onSignIn?: () => void;
}) {
  const { t } = useApp();
  if (guest) return onSignIn ? <button type="button" className="project-button" onClick={onSignIn} data-report-sign-in><Flag size={16} /> {t('reportSignIn')}</button> : null;
  return <>
    {report && <button type="button" className="project-button" onClick={report} data-report><Flag size={16} /> {t('reportDo')}</button>}
    {blocking && <button type="button" className="project-button" onClick={blocking} data-block><Ban size={16} /> {t('blockDo')}</button>}
  </>;
}
