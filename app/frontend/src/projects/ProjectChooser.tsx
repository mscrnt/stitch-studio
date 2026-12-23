// ST-160: Add to project. One small chooser over the person's own projects: Add, Open project where the pattern is
// already there (as its own pattern or added), and New project through the usual form. Reading never makes a project.
// With `revision`, such as a written pattern or chart just approved, Add adds exactly that saved version. A project that
// has the pattern keeps the version it has: Open project opens that one, and says so.
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { FolderOpen, Plus, Search, X } from 'lucide-react';
import { useApp } from './app.ts';
import { useDialog } from '../components/dialog.tsx';
import { EndedNotice } from '../offline/Ended.tsx';
import { useStatus } from '../offline/Offline.tsx';
import { addProjectPattern, ApiError, listProjects } from './api.ts';
import { isEnded, type ProjectSummary } from './types.ts';
import './projects.css';

interface Pattern { id: string; title: string }

/** Whether this project already holds the pattern: as its own pattern, or added to it. */
export const holds = (project: ProjectSummary, recipeId: string) =>
  project.recipe_id === recipeId || Boolean(project.pattern_ids?.includes(recipeId));

export default function ProjectChooser({ pattern, revision, onClose, onOpen, onNew }: {
  pattern: Pattern; revision?: string; onClose: () => void; onOpen: (projectId: string) => void; onNew: () => void;
}) {
  const { t } = useApp();
  const { online } = useStatus();
  const id = useId();
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [search, setSearch] = useState('');
  const [adding, setAdding] = useState('');
  const [added, setAdded] = useState<string[]>([]);
  const [other, setOther] = useState<string[]>([]);   // projects found to have another version of it already
  const [error, setError] = useState('');
  const dialog = useRef<HTMLDivElement>(null);
  const alive = useRef(true);
  useEffect(() => () => { alive.current = false; }, []);
  const { request, backdrop } = useDialog(dialog, { onClose, busy: Boolean(adding) });

  useEffect(() => {
    listProjects()
      .then(found => { if (alive.current) setProjects(found); })
      .catch(() => { if (alive.current) { setProjects([]); setError(t('projectActionFailed')); } });
  }, []);

  // Every project of this person (ST-160 decision): where the pattern already is first, then open ones, then ended ones.
  const shown = useMemo(() => {
    const words = search.trim().toLowerCase();
    return (projects ?? [])
      .filter(project => !words || `${project.name} ${project.pattern_title}`.toLowerCase().includes(words))
      .sort((one, other) => Number(holds(other, pattern.id)) - Number(holds(one, pattern.id))
        || Number(isEnded(one.status)) - Number(isEnded(other.status)));
  }, [projects, search, pattern.id]);

  const add = async (project: ProjectSummary) => {
    setAdding(project.id); setError('');
    try {
      await addProjectPattern(project.id, pattern.id, revision);   // a second press or a lost answer finds the same one
      if (alive.current) setAdded(list => [...list, project.id]);
    } catch (problem) {
      const code = problem instanceof ApiError ? problem.code : '';
      if (!alive.current) return;
      if (code === 'pattern_added_other_version') setOther(list => [...list, project.id]);
      setError(t(code === 'pattern_files_missing' ? 'projectPatternFilesMissing' : code === 'pattern_added_other_version' ? 'projectAddOtherVersion' : 'projectActionFailed'));
    } finally {
      if (alive.current) setAdding('');
    }
  };

  return createPortal(
    <div className="modal-overlay" {...backdrop}>
      <div ref={dialog} className="project-dialog project-chooser" role="dialog" aria-modal="true" aria-labelledby={`${id}-title`}
        tabIndex={-1} data-project-chooser>
        <EndedNotice />
        <header>
          <h2 id={`${id}-title`}>{t('projectAddTitle')}</h2>
          <button type="button" className="project-icon-button" onClick={request} disabled={Boolean(adding)} aria-label={t('close')}><X size={20} /></button>
        </header>
        <div className="project-dialog-body">
          <p className="project-dialog-pattern">{t('projectPattern')}: <strong>{pattern.title}</strong></p>
          <button type="button" className="project-button project-button--main project-chooser-new" data-chooser-new
            disabled={!online || Boolean(adding)} title={online ? undefined : t('needsConnection')} onClick={onNew}>
            <Plus size={16} /> {t('projectNew')}
          </button>
          {(projects?.length ?? 0) > 3 && (
            <label className="project-chooser-search">
              <Search size={16} aria-hidden="true" />
              <input type="search" value={search} placeholder={t('projectAddSearch')} aria-label={t('projectAddSearch')}
                onChange={event => setSearch(event.target.value)} />
            </label>
          )}
          {projects === null ? <p className="project-hint" role="status">{t('loading')}</p> : (
            <ul className="project-chooser-list" aria-label={t('navProjectsShort')}>
              {shown.map(project => {
                const there = holds(project, pattern.id) || added.includes(project.id) || other.includes(project.id);
                // Asked for one version, a project that had the pattern before opens with the version it keeps.
                const saved = Boolean(revision) && there && !added.includes(project.id);
                return (
                  <li key={project.id} data-chooser-project={project.id}>
                    <span className="project-chooser-name">
                      <strong>{project.name}</strong>
                      <small>{project.recipe_id === pattern.id ? t('projectAddOwnPattern') : project.pattern_title}</small>
                      {saved && <small data-chooser-saved>{t('projectAddSavedVersion')}</small>}
                    </span>
                    {there
                      ? <button type="button" className="project-button" data-chooser-open onClick={() => onOpen(project.id)}>
                        <FolderOpen size={16} /> {t('projectOpen')}</button>
                      : <button type="button" className="project-button" data-chooser-add disabled={!online || Boolean(adding)}
                        aria-busy={adding === project.id} onClick={() => void add(project)}
                        aria-label={`${t('projectAddButton')}: ${project.name}`}>
                        <Plus size={16} /> {t('projectAddButton')}</button>}
                  </li>
                );
              })}
              {shown.length === 0 && <li className="project-hint">{search ? t('projectAddNoMatch') : t('projectAddNone')}</li>}
            </ul>
          )}
          {error && <p className="project-error" role="alert">{error}</p>}
        </div>
      </div>
    </div>,
    document.body);
}
