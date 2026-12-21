import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { createPortal } from 'react-dom';
import { Play, Upload, X } from 'lucide-react';
import { useApp } from './app.ts';
import ImportWizard from '../components/ImportWizard.jsx';
import { useDialog } from '../components/dialog.tsx';
import { EndedNotice } from '../offline/Ended.tsx';
import { useStatus } from '../offline/Offline.tsx';
import { isCurrent } from '../offline/visit.ts';
import { fetchRecipe, fetchRecipes } from '../utils/api.js';
import { ApiError, createProject, listRevisions, newId } from './api.ts';
import { fill, formatDate } from './text.ts';
import type { Project, RevisionSummary } from './types.ts';
import './projects.css';

interface Pattern { id: string; title: string }

export default function NewProjectDialog({ pattern: fixed, revision: chosen, onClose, onCreated }: {
  /** revision: a saved version to start from, already chosen, such as one just approved with a written pattern. */
  pattern?: Pattern; revision?: string; onClose: () => void; onCreated: (project: Project) => void | Promise<void>;
}) {
  const { t, language, user, visit } = useApp();
  const { online } = useStatus();
  const id = useId();
  const [pattern, setPattern] = useState<Pattern | null>(fixed ?? null);
  const [search, setSearch] = useState('');
  const [found, setFound] = useState<Pattern[] | null>(null);
  const [revisions, setRevisions] = useState<RevisionSummary[]>([]);
  const [revisionId, setRevisionId] = useState(chosen ?? '');
  const [name, setName] = useState('');
  const [later, setLater] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  // Importing a pattern from here: the importer opens over this form, which waits unseen with everything in it.
  const [importing, setImporting] = useState(false);
  const [imported, setImported] = useState<Pattern[]>([]);   // saved through the importer, offered first
  const importedNow = useRef<Pattern[]>([]);
  const [looked, setLooked] = useState(0);
  const alive = useRef(true);
  useEffect(() => () => { alive.current = false; }, []);
  // One key for this dialog: pressing the button again after a lost answer finds the same project.
  const creationKey = useRef(newId());
  const dialog = useRef<HTMLFormElement>(null);

  const { request, backdrop } = useDialog(dialog, { onClose, busy, dirty: Boolean(name.trim() || revisionId !== (chosen ?? '') || later || (pattern && !fixed)) });

  useEffect(() => {
    if (fixed) return undefined;
    let current = true;
    const timer = setTimeout(() => {
      fetchRecipes({ search, per_page: 30 })
        .then((answer: { recipes: Pattern[] }) => { if (current) setFound(answer.recipes); })
        .catch(() => { if (current) setError(t('projectActionFailed')); });
    }, 200);
    return () => { current = false; clearTimeout(timer); };
  }, [fixed, search, looked]);

  useEffect(() => {
    setRevisions([]);
    setRevisionId(chosen ?? '');
    if (!pattern) return undefined;
    let current = true;
    listRevisions(pattern.id).then(answer => {
      // The one that matches the pattern today is already offered as "As it is now".
      if (current) setRevisions(answer.revisions.filter(item => item.id !== answer.current_revision_id));
    }, () => { /* the server checks the choice again when the project is created */ });
    return () => { current = false; };
  }, [pattern]);

  const remember = (saved: Pattern) => {
    importedNow.current = [saved, ...importedNow.current.filter(item => item.id !== saved.id)];
    setImported(importedNow.current);
  };
  /** Back from the importer. A pattern it saved, or an earlier one it pointed to, becomes the choice; nothing starts yet. */
  const back = async (chosenId?: string) => {
    const at = visit;
    let picked = importedNow.current.find(item => item.id === chosenId) ?? null;
    if (chosenId && !picked) {
      try { const recipe = await fetchRecipe(chosenId); picked = { id: recipe.id, title: recipe.title }; } catch { /* gone: the choice stays as it was */ }
    }
    if (!alive.current || !isCurrent(at)) return;
    setImporting(false);
    setLooked(n => n + 1);
    if (picked) { remember(picked); setPattern(picked); } else if (chosenId) setError(t('projectActionFailed'));
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!pattern || busy) return;
    setBusy(true);
    setError('');
    try {
      await onCreated(await createProject({
        recipe_id: pattern.id, name, status: later ? 'planned' : 'active', creation_key: creationKey.current,
        ...(revisionId ? { revision_id: revisionId } : {}),
      }));
    } catch (reason) {
      const code = reason instanceof ApiError ? reason.code : '';
      setError(t(code === 'pattern_files_missing' ? 'projectPatternFilesMissing' : 'projectActionFailed'));
      setBusy(false);
    }
  };

  const offered = [...imported, ...(pattern && !imported.some(item => item.id === pattern.id) ? [pattern] : [])]
    .filter(item => !found?.some(other => other.id === item.id));

  return <>{createPortal(
    <div className="modal-overlay" style={importing ? { display: 'none' } : undefined} {...backdrop}>
      <form ref={dialog} className="project-dialog" role="dialog" aria-modal="true" aria-labelledby={`${id}-title`}
        tabIndex={-1} onSubmit={submit}>
        <EndedNotice />
        <header>
          <h2 id={`${id}-title`}>{t('projectNew')}</h2>
          <button type="button" className="project-icon-button" onClick={request} disabled={busy} aria-label={t('close')}><X size={20} /></button>
        </header>
        <div className="project-dialog-body">
          {fixed ? <p className="project-dialog-pattern">{t('projectPattern')}: <strong>{fixed.title}</strong></p> : (
            <fieldset className="project-field">
              <legend>{t('projectPattern')}</legend>
              <input type="search" value={search} placeholder={t('projectPatternSearch')} aria-label={t('projectPatternSearch')}
                onChange={event => setSearch(event.target.value)}
                onKeyDown={event => { if (event.key === 'Enter') event.preventDefault(); }} />
              <button type="button" className="project-button project-import" data-project-import disabled={!online || busy}
                title={online ? undefined : t('needsConnection')} onClick={() => { setError(''); setImporting(true); }}>
                <Upload size={16} /> {t('projectImportPattern')}
              </button>
              <div className="project-choices">
                {offered.map(item => (
                  <label key={item.id}>
                    <input type="radio" name={`${id}-pattern`} checked={pattern?.id === item.id} onChange={() => setPattern(item)} />
                    <span>{item.title}</span>
                  </label>
                ))}
                {found?.map(item => (
                  <label key={item.id}>
                    <input type="radio" name={`${id}-pattern`} checked={pattern?.id === item.id} onChange={() => setPattern(item)} />
                    <span>{item.title}</span>
                  </label>
                ))}
                {found?.length === 0 && <p>{t('projectPatternNone')}</p>}
              </div>
            </fieldset>
          )}
          <label className="project-field">
            <span>{t('projectName')}</span>
            <input value={name} maxLength={200} onChange={event => setName(event.target.value)} placeholder={pattern?.title} aria-describedby={`${id}-name`} />
            <small id={`${id}-name`}>{t('projectNameHint')}</small>
          </label>
          {revisions.length > 0 && (
            <label className="project-field">
              <span>{t('projectVersion')}</span>
              <select value={revisionId} onChange={event => setRevisionId(event.target.value)}>
                <option value="">{t('projectVersionCurrent')}</option>
                {revisions.map(item => (
                  <option key={item.id} value={item.id}>
                    {fill(t('projectVersionSaved'), { n: item.number, date: formatDate(item.captured_at, language) })}
                    {item.native ? ` · ${item.native.schema === 'stitch-native-transfer' ? t('passVersionMark') : fill(t('nativeVersionMark'), { n: item.native.source_number })}` : ''}
                    {item.charts ? ` · ${fill(t('chartPassCount'), { count: item.charts })}` : ''}
                  </option>
                ))}
              </select>
            </label>
          )}
          <p className="project-hint">{t('projectVersionHint')}</p>
          <label className="project-check">
            <input type="checkbox" checked={later} onChange={event => setLater(event.target.checked)} />
            <span>{t('projectStartLater')}</span>
          </label>
          {error && <p className="project-error" role="alert">{error}</p>}
        </div>
        <footer>
          <button type="button" className="project-button" onClick={request} disabled={busy}>{t('cancel')}</button>
          <button type="submit" className="project-button project-button--main" disabled={!pattern || busy}>
            <Play size={16} /> {later ? t('projectNew') : t('startProject')}
          </button>
        </footer>
      </form>
    </div>,
    document.body,
  )}
  {/* Beside the form, not inside it: nothing the importer submits reaches this form. */}
  {importing && (
    <ImportWizard key={user?.library} purpose="project" onClose={() => void back()} onOpenRecipe={(chosen: string) => void back(chosen)}
      onRecipeAdded={(saved?: Pattern) => { if (saved && isCurrent(visit)) remember(saved); }} />
  )}
  </>;
}
