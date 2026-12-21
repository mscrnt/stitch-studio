import { useEffect, useState } from 'react';
import { fetchFile } from '../projects/api.ts';
import { listRevisions } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill, formatDate } from '../projects/text.ts';
import type { RevisionSummary } from '../projects/types.ts';
import { FormDialog } from '../stash/parts.tsx';
import { explain, fileSize, listOriginals, revisionText, type Original, type PatternText as Text } from './api.ts';
import PatternText from './PatternText.tsx';
import NativeReader, { readApproved, startPlace } from '../projects/NativeReader.tsx';
import ChartView from './ChartView.tsx';
import type { NativeIndex } from '../projects/nativeNav.ts';
import type { NativePlace } from '../projects/types.ts';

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
  // An approved written pattern, read here only: the place in it is not kept anywhere.
  const [written, setWritten] = useState<{ revision: RevisionSummary; index: NativeIndex; place: NativePlace } | null>(null);
  const [charted, setCharted] = useState<RevisionSummary | null>(null);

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
  const readWritten = async (revision: RevisionSummary) => {
    setError('');
    const { sha256, size } = revision.native ?? {};
    try {
      if (!sha256 || size === undefined) throw new Error('native');
      const { data } = await fetchFile(`/recipes/${encodeURIComponent(recipe.id)}/revisions/${encodeURIComponent(revision.id)}/native`);
      const index = await readApproved(await data.arrayBuffer(), sha256, size);
      const { place } = startPlace(index, '');
      if (place) setWritten({ revision, index, place });
    } catch (reason) {
      setError(reason instanceof Error && (reason.name === 'NativeError' || reason.message === 'native' || reason.message.startsWith('written pattern'))
        ? t('readerProblem_damaged') : explain(reason, t));
    }
  };
  const name = (revision: RevisionSummary) => fill(t('projectVersionSaved'), { n: revision.number, date: formatDate(revision.captured_at, language) });

  return (
    <FormDialog title={t('historyTitle')} t={t} wide error={error} onClose={onClose}
      footer={(reading || written || charted) && <button type="button" className="project-button" onClick={() => { setReading(null); setWritten(null); setCharted(null); }}>{t('back')}</button>}>
      {charted ? (
        <ChartView recipe={recipe.id} revision={charted} t={t} language={language} />
      ) : written ? (
        <section aria-label={name(written.revision)} data-library-reader>
          <h3>{name(written.revision)}</h3>
          <NativeReader written={written.revision.native} index={written.index} place={written.place} onPlace={place => setWritten({ ...written, place })} t={t} />
        </section>
      ) : reading ? (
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
                {item.native?.schema === 'stitch-native-transfer' && <span className="project-badge" data-received-native>{t('passVersionMark')}</span>}
                <div>
                  {(Boolean(item.has_text) || recipe.file_type === 'pdf') && <button type="button" className="project-button" onClick={() => void read(item)}>{t('historyRead')}</button>}
                  {item.native && <button type="button" className="project-button" data-read-written onClick={() => void readWritten(item)}>{t('readerShow')}</button>}
                  {(item.charts ?? 0) > 0 && <button type="button" className="project-button" data-read-charts onClick={() => setCharted(item)}>{fill(t('chartsShow'), { n: item.charts ?? 0 })}</button>}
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
