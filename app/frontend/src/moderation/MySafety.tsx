/** In one's account: whom one blocked, and one's own reports with what became of them. Both only for oneself. */
import { useCallback, useEffect, useState } from 'react';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import { when } from '../social/parts.tsx';
import { blocks as listBlocks, explain, myReports, unblock, type Block, type MyReports } from './api.ts';

export default function MySafety() {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [blocked, setBlocked] = useState<Block[] | null>(null);
  const [reports, setReports] = useState<MyReports | null>(null);
  const [failed, setFailed] = useState('');
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => {
    Promise.all([listBlocks(), myReports()]).then(([found, mine]) => { setBlocked(found.blocks); setReports(mine); setFailed(''); },
      problem => setFailed(explain(problem, t, 'socialLoadFailed')));
  }, [language]);
  useEffect(() => { if (online) load(); }, [online, load]);
  const free = async (item: Block) => {
    setBusy(true);
    try { setBlocked((await unblock(item.handle)).blocks); setFailed(''); } catch (problem) { setFailed(explain(problem, t)); }
    setBusy(false);
  };
  return (
    <section className="social-profile" data-my-safety>
      <h4 className="subsection-heading">{t('blockList')}</h4>
      <p className="settings-row-sub">{t('blockListText')}</p>
      {!online && <p className="project-hint">{t('socialNeedsConnection')}</p>}
      {failed && <p className="project-error" role="alert">{failed} <button type="button" className="project-button" onClick={load}>{t('saveRetryNow')}</button></p>}
      {blocked && (blocked.length ? <ul className="shared-list" data-block-list>{blocked.map(item => (
        <li key={item.handle} className="shared-made" data-blocked-row>
          <div><strong>{item.label || t('blockUnnamed')}</strong><span>{fill(t('blockSince'), { time: when(item.since, language) })}</span></div>
          <div className="household-actions">
            <button type="button" className="project-button" disabled={busy || !online} onClick={() => void free(item)} data-unblock
              aria-label={`${t('blockUndoDo')}: ${item.label || t('blockUnnamed')}`}>{t('blockUndoDo')}</button>
          </div>
        </li>
      ))}</ul> : <p className="project-hint" data-no-blocks>{t('blockNone')}</p>)}
      {blocked && blocked.length > 0 && <p className="project-hint">{t('blockUndo')}</p>}

      <h4 className="subsection-heading">{t('reportMine')}</h4>
      <p className="settings-row-sub">{t('reportMineText')}</p>
      {reports && (reports.reports.length ? <ul className="shared-list" data-my-reports>{reports.reports.map(item => (
        <li key={item.id} className="shared-made" data-my-report={item.disposition}>
          <div><strong>{t(`reportKind_${item.kind}`)} · {t(`reportDisposition_${item.disposition}`)}</strong>
            <span>{fill(t('reportSentAt'), { time: when(item.created_at, language) })}{item.decided_at && ` · ${fill(t('reportDecidedAt'), { time: when(item.decided_at, language) })}`}</span>
            {item.reason && <p className="social-body">{item.reason}</p>}</div>
        </li>
      ))}</ul> : <p className="project-hint" data-no-reports>{t('reportNone')}</p>)}
      {reports && <p className="project-hint">{fill(t('reportLimits'), { open: reports.limits.open, hour: reports.limits.per_hour })} {t('reportKept')}</p>}
    </section>
  );
}
