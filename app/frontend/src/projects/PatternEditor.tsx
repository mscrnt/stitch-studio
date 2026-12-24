/**
 * ST-171: the Pattern Editor, as My Studio's heading offers it. It is no new editor and no place: it shows the three ways
 * into the existing one. Write a new pattern opens the same form as before; Import a pattern opens the same import with
 * its review; Edit one of my patterns lists one's own patterns (My patterns, never what others shared or the Community)
 * and opens the chosen one in the pattern's own Edit, where the server still decides what may be changed.
 *
 * Opening this, searching and closing it again make nothing: the list is only read. Creating or saving stays the
 * deliberate step in the form that follows.
 */
import { useEffect, useState } from 'react';
import { FilePlus2, FileUp, Pencil, X } from 'lucide-react';
import { Dialog } from '../components/dialog.tsx';
import { useStatus } from '../offline/Offline.tsx';
import { fetchRecipes } from '../utils/api';
import { useApp } from './app.ts';
import { isCurrent } from '../offline/visit.ts';
import './workshop.css';

type Pattern = { id: string; title: string };

export default function PatternEditor({ onWrite, onImport, onEdit, onClose }: {
  onWrite: () => void; onImport: () => void; onEdit: (id: string) => void; onClose: () => void;
}) {
  const { t, visit } = useApp();
  const { online } = useStatus();
  const [choosing, setChoosing] = useState(false);
  const [search, setSearch] = useState('');
  const [found, setFound] = useState<{ patterns: Pattern[]; more: boolean } | null>(null);
  const [failed, setFailed] = useState(false);

  // Only while choosing a pattern to edit, and only reading: the first page of one's own patterns for what is typed.
  useEffect(() => {
    if (!choosing || !online) return undefined;
    let alive = true;
    setFailed(false);
    const timer = setTimeout(() => {
      fetchRecipes({ search: search.trim(), page: 1, per_page: 30 })
        .then((answer: { recipes?: Pattern[]; pages?: number }) => {
          if (alive && isCurrent(visit)) setFound({ patterns: answer.recipes ?? [], more: (answer.pages ?? 1) > 1 });
        }, () => { if (alive && isCurrent(visit)) setFailed(true); });
    }, search ? 250 : 0);
    return () => { alive = false; clearTimeout(timer); };
  }, [choosing, search, online, visit]);

  return (
    <Dialog label={t('studioPatternEditor')} className="project-dialog pattern-editor-dialog" onClose={onClose}>
      {close => <>
        <header>
          <h2>{t('studioPatternEditor')}</h2>
          <button type="button" className="project-icon-button" onClick={close} aria-label={t('close')}><X size={20} /></button>
        </header>
        <div className="project-dialog-body" data-pattern-editor>
          {!choosing ? <>
            <p className="project-hint">{t('patternEditorIntro')}</p>
            <div className="pattern-editor-ways">
              <button type="button" className="project-button" data-pattern-editor-way="write" disabled={!online} onClick={() => { onClose(); onWrite(); }}>
                <FilePlus2 size={18} aria-hidden="true" /><span>{t('patternEditorWrite')}</span></button>
              <button type="button" className="project-button" data-pattern-editor-way="import" disabled={!online} onClick={() => { onClose(); onImport(); }}>
                <FileUp size={18} aria-hidden="true" /><span>{t('patternEditorImport')}</span></button>
              <button type="button" className="project-button" data-pattern-editor-way="edit" onClick={() => setChoosing(true)}>
                <Pencil size={18} aria-hidden="true" /><span>{t('patternEditorEdit')}</span></button>
            </div>
            {!online && <p className="project-note" role="status">{t('needsConnection')}</p>}
          </> : <>
            <label className="project-field pattern-editor-search">
              <span>{t('patternEditorChoose')}</span>
              <input type="search" value={search} onChange={event => setSearch(event.target.value)} autoFocus
                placeholder={t('patternEditorSearch')} data-pattern-editor-search />
            </label>
            {!online ? <p className="project-note" role="status">{t('needsConnection')}</p>
              : failed ? <p className="project-error" role="alert">{t('patternEditorFailed')}</p>
              : !found ? <p className="project-hint">{t('loading')}</p>
              : !found.patterns.length ? <p className="project-hint" data-pattern-editor-none>{t('patternEditorNone')}</p>
              : <ul className="pattern-editor-list" aria-label={t('patternsMine')}>
                  {found.patterns.map(pattern => (
                    <li key={pattern.id}>
                      <button type="button" className="pattern-editor-pattern" data-pattern-editor-pattern={pattern.id}
                        onClick={() => { onClose(); onEdit(pattern.id); }}>
                        <Pencil size={16} aria-hidden="true" /><span>{pattern.title}</span></button>
                    </li>
                  ))}
                </ul>}
            {found?.more && <p className="project-hint">{t('patternEditorMore')}</p>}
          </>}
        </div>
        <footer>
          {choosing && <button type="button" className="project-button" onClick={() => { setChoosing(false); setSearch(''); setFound(null); }}>{t('back')}</button>}
          <button type="button" className="project-button project-button--main" onClick={close}>{t('cancel')}</button>
        </footer>
      </>}
    </Dialog>
  );
}
