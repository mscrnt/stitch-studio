import { useEffect, useState } from 'react';
import { listRevisions } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill, formatDate } from '../projects/text.ts';
import type { RevisionSummary } from '../projects/types.ts';
import { FormDialog } from '../stash/parts.tsx';
import { explain, fileSize, listOriginals, revisionText, type Original, type PatternText as Text } from './api.ts';
import PatternText from './PatternText.tsx';

/** The files as they arrived, and every version that a save or a project recorded. Nothing can be changed here. */
export default function HistoryDialog({ recipe, onExport, onClose }: {
  recipe: { id: string; title: string; file_type: string }; onExport: (revision: RevisionSummary) => void; onClose: () => void;
}) {
  const { t, language } = useApp();
  const [originals, setOriginals] = useState<Original[] | null>(null);
  const [revisions, setRevisions] = useState<RevisionSummary[] | null>(null);
  const [today, setToday] = useState<string | null>(null);
  const [reading, setReading] = useState<{ revision: RevisionSummary; text: Text | null } | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let current = true;
    Promise.all([listOriginals(recipe.id), listRevisions(recipe.id)]).then(([files, answer]) => {
      if (!current) return;
      setOriginals(files);
      setRevisions(answer.revisions);
      setToday(answer.current_revision_id);
    }, reason => { if (current) setError(explain(reason, t)); });
    return () => { current = false; };
  }, [recipe.id]);

  const read = async (revision: RevisionSummary) => {
    setError('');
    try { setReading({ revision, text: await revisionText(recipe.id, revision.id) }); } catch (reason) { setError(explain(reason, t)); }
  };
  const name = (revision: RevisionSummary) => fill(t('projectVersionSaved'), { n: revision.number, date: formatDate(revision.captured_at, language) });

  return (
    <FormDialog title={t('historyTitle')} t={t} wide error={error} onClose={onClose}
      footer={reading && <button type="button" className="project-button" onClick={() => setReading(null)}>{t('back')}</button>}>
      {reading ? (
        <section aria-label={name(reading.revision)}>
          <h3>{name(reading.revision)}</h3>
          {reading.text ? <>
            <p className="project-hint">{t(`textState_${reading.text.origin}`)}</p>
            <PatternText content={reading.text.content} format={reading.text.format} prefix="history" />
          </> : <p>{t('textState_none')}</p>}
        </section>
      ) : <>
        <section>
          <h3>{t('historyOriginals')}</h3>
          <p className="project-hint">{t(originals?.some(item => item.origin === 'found') ? 'historyFound' : 'historyOriginalsHint')}</p>
          <ul className="history-list">
            {originals?.map(item => (
              <li key={item.position}>
                <strong>{item.filename}</strong>
                <span>{fileSize(item.size)}{item.added_at && ` · ${formatDate(item.added_at, language)}`}</span>
                {item.source_url && <a href={item.source_url} target="_blank" rel="noopener noreferrer">{item.source_url}</a>}
              </li>
            ))}
          </ul>
        </section>
        <section>
          <h3>{t('historyVersions')}</h3>
          <p className="project-hint">{t('historyVersionsHint')}</p>
          {!revisions && !error && <p role="status">{t('loading')}</p>}
          {revisions?.length === 0 && <p>{t('historyNone')}</p>}
          <ul className="history-list">
            {revisions?.map(item => (
              <li key={item.id} data-revision={item.number}>
                <strong>{name(item)}</strong>
                {item.id === today && <span className="project-badge">{t('historyToday')}</span>}
                <div>
                  {(Boolean(item.has_text) || recipe.file_type === 'pdf') && <button type="button" className="project-button" onClick={() => void read(item)}>{t('historyRead')}</button>}
                  <button type="button" className="project-button" onClick={() => onExport(item)}>{t('exportAction')}</button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      </>}
    </FormDialog>
  );
}
