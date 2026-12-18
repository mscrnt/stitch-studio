/** One's own product suggestions for the shared catalog: what waits, what was decided and why, and the way to change,
 *  withdraw or delete them. Nobody else's suggestions are ever here. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Download, Pencil, Trash2, Undo2 } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { fill, formatDate } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import type { Barcode } from './barcode.ts';
import { EXPORT_ADDRESS, explain, forget, isUnsure, mine, operations, withdraw, type Suggestion } from './catalog.ts';
import { FormDialog } from './parts.tsx';
import SuggestDialog from './SuggestDialog.tsx';
import '../publishing/publishing.css';

export default function MySuggestions({ onClose }: { onClose: () => void }) {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [found, setFound] = useState<Suggestion[] | null>(null);
  const [days, setDays] = useState(90);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const [editing, setEditing] = useState<Suggestion | null>(null);
  const ops = useRef(operations()).current;

  const load = useCallback(() => {
    mine().then(answer => { setFound(answer.submissions); setDays(answer.days); setError(''); }, problem => setError(explain(problem, t, 'stashLoadFailed')));
  }, [t]);
  useEffect(() => { if (online) load(); }, [online, load]);

  const act = async (item: Suggestion, what: 'withdraw' | 'forget') => {
    const key = `${what}:${item.id}:${item.version}`;
    setBusy(item.id);
    setError('');
    try {
      await (what === 'withdraw' ? withdraw(item.id, ops.of(key), item.version) : forget(item.id));
      ops.done(key);
      load();
    } catch (problem) {
      if (!isUnsure(problem)) ops.done(key);
      setError(explain(problem, t));
      load();
    }
    setBusy('');
  };

  return (
    <>
      <FormDialog title={t('catalogMine')} t={t} wide onClose={onClose} error={error}
        footer={online && <a className="project-button" href={EXPORT_ADDRESS} download data-export><Download size={16} /> {t('catalogExport')}</a>}>
        <p className="project-hint">{fill(t('catalogMineHint'), { days })}</p>
        {!online && <p className="project-note">{t('stockNeedsConnection')}</p>}
        {!found && !error && online && <p role="status">{t('loading')}</p>}
        {found?.length === 0 && <p>{t('catalogMineEmpty')}</p>}
        <ul className="publish-list catalog-list">
          {found?.map(item => {
            const feedback = item.rounds.filter(round => round.feedback);
            return (
              <li key={item.id} data-suggestion={item.id} data-state={item.state}>
                <div className="publish-row">
                  <strong>{item.name || t('catalogForgotten')}</strong>
                  <span className="project-badge">{t(`catalogState_${item.state}`)}</span>
                </div>
                <span className="project-hint">
                  {item.barcode && <>{item.barcode} · </>}{t(item.kind === 'correction' ? 'catalogKind_correction' : 'catalogKind_new')} · {formatDate(item.updated_at, language)}
                  {item.purge_after && !item.purged && <> · {fill(t('catalogKeptUntil'), { date: formatDate(item.purge_after, language) })}</>}
                </span>
                {item.stale && <p className="project-note" data-stale>{t('catalogStaleMine')}</p>}
                {feedback.map(round => <p key={round.number} className="publish-feedback" data-feedback>{round.feedback}</p>)}
                <div className="lot-actions">
                  {item.state === 'pending' && <>
                    <button type="button" className="project-button" disabled={!online || busy === item.id} onClick={() => setEditing(item)}>
                      <Pencil size={16} /> {t('catalogChange')}</button>
                    <button type="button" className="project-button" disabled={!online || busy === item.id} data-withdraw onClick={() => void act(item, 'withdraw')}>
                      <Undo2 size={16} /> {t('catalogWithdraw')}</button>
                  </>}
                  {item.state !== 'pending' && !item.purged && (
                    <button type="button" className="project-button" disabled={!online || busy === item.id} data-forget onClick={() => void act(item, 'forget')}>
                      <Trash2 size={16} /> {t('catalogForget')}</button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      </FormDialog>
      {editing && <SuggestDialog barcode={{ digits: editing.barcode, type: editing.barcode_type || 'ean13' } as Barcode} editing={editing}
        onClose={() => setEditing(null)} onSent={() => { setEditing(null); load(); }} />}
    </>
  );
}
