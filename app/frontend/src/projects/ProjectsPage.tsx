import { useCallback, useEffect, useRef, useState } from 'react';
import { Plus } from 'lucide-react';
import { useApp } from './app.ts';
import { LeftBehind, useStatus } from '../offline/Offline.tsx';
import { browseProjects } from './api.ts';
import NewProjectDialog from './NewProjectDialog.tsx';
import ProjectCard from './ProjectCard.tsx';
import Upcoming from './Upcoming.tsx';
import { ENDED_STATUSES, OPEN_STATUSES, isEnded, type ProjectStatus, type ProjectSummary } from './types.ts';
import './projects.css';

type Filter = 'open' | 'all' | ProjectStatus;
const FILTERS: Filter[] = ['open', ...OPEN_STATUSES, ...ENDED_STATUSES, 'all'];

export default function ProjectsPage({ onOpen }: { onOpen: (id: string) => void }) {
  const { t } = useApp();
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [filter, setFilter] = useState<Filter>('open');
  const [failed, setFailed] = useState(false);
  const [local, setLocal] = useState(false);
  const { online } = useStatus();
  const [creating, setCreating] = useState(false);
  const mounted = useRef(true);

  const load = useCallback(() => {
    setFailed(false);
    browseProjects().then(
      answer => { if (mounted.current) { setProjects(answer.projects); setLocal(answer.local); } },
      () => { if (mounted.current) { setFailed(true); setProjects(null); } });
  }, [online]);
  useEffect(() => { mounted.current = true; load(); return () => { mounted.current = false; }; }, [load]);

  const matches = (project: ProjectSummary, wanted: Filter) =>
    wanted === 'all' || (wanted === 'open' ? !isEnded(project.status) : project.status === wanted);
  const shown = projects?.filter(project => matches(project, filter)) ?? [];
  const label = (item: Filter) => t(item === 'open' ? 'projectsOpen' : item === 'all' ? 'projectsAll' : `project_${item}`);

  return (
    <div className="projects-page">
      <header className="projects-head">
        <div>
          <h1>{t('tabProjects')}</h1>
          <p>{t('projectsIntro')}</p>
        </div>
        <button type="button" className="project-button project-button--main" disabled={!online} title={online ? undefined : t('needsConnection')} onClick={() => setCreating(true)}>
          <Plus size={18} /> {t('projectNew')}
        </button>
      </header>
      <Upcoming onOpen={onOpen} />
      <div className="projects-filter" role="group" aria-label={t('projectsFilter')}>
        {FILTERS.map(item => (
          <button type="button" key={item} aria-pressed={filter === item} onClick={() => setFilter(item)}>
            {label(item)}{projects && <small>{projects.filter(project => matches(project, item)).length}</small>}
          </button>
        ))}
      </div>
      {local && <p className="project-note">{t('projectsOffline')}</p>}
      {projects && !local && <LeftBehind projects={projects} onOpen={onOpen} />}
      {failed && (
        <p className="project-error" role="alert">{t('projectsLoadFailed')} <button type="button" onClick={load}>{t('saveRetryNow')}</button></p>
      )}
      {projects && shown.length === 0 && (
        <div className="projects-empty">
          <p>{t(local ? 'projectsNoneOffline' : 'projectsNone')}</p>
          <button type="button" className="project-button" disabled={!online} onClick={() => setCreating(true)}><Plus size={16} /> {t('projectNew')}</button>
        </div>
      )}
      <div className="projects-grid">
        {shown.map(project => <ProjectCard key={project.id} project={project} onOpen={onOpen} />)}
      </div>
      {creating && <NewProjectDialog onClose={() => setCreating(false)} onCreated={project => onOpen(project.id)} />}
    </div>
  );
}
