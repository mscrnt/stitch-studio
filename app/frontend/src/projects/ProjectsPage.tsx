import { useCallback, useEffect, useRef, useState } from 'react';
import { Plus } from 'lucide-react';
import { useApp } from './app.ts';
import { StudioHeading } from './WorkshopNav.tsx';
import { LeftBehind, useStatus } from '../offline/Offline.tsx';
import { browseProjects } from './api.ts';
import { fetchRecipes, thumbnailUrl } from '../utils/api.js';
import NewProjectDialog from './NewProjectDialog.tsx';
import ProjectCard from './ProjectCard.tsx';
import Upcoming from './Upcoming.tsx';
import ShoppingSummary from '../stash/ShoppingSummary.tsx';
import { ENDED_STATUSES, OPEN_STATUSES, isEnded, type ProjectStatus, type ProjectSummary } from './types.ts';
import './projects.css';

type Filter = 'open' | 'all' | ProjectStatus;
const FILTERS: Filter[] = ['open', ...OPEN_STATUSES, ...ENDED_STATUSES, 'all'];

export default function ProjectsPage({ onOpen, onShopping }: { onOpen: (id: string) => void; onShopping: () => void }) {
  const { t } = useApp();
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [filter, setFilter] = useState<Filter>('open');
  const [failed, setFailed] = useState(false);
  const [local, setLocal] = useState(false);
  const { online } = useStatus();
  const [creating, setCreating] = useState(false);
  const [pattern, setPattern] = useState<{id:string;title:string}|undefined>();
  const [patterns, setPatterns] = useState<{id:string;title:string;thumbnail_path?:string;thumbnail_version?:number}[]>([]);
  const mounted = useRef(true);

  const load = useCallback(() => {
    setFailed(false);
    browseProjects().then(
      answer => { if (mounted.current) { setProjects(answer.projects); setLocal(answer.local); } },
      () => { if (mounted.current) { setFailed(true); setProjects(null); } });
  }, [online]);
  useEffect(() => { mounted.current = true; load(); return () => { mounted.current = false; }; }, [load]);
  useEffect(() => {
    let current = true;
    setPatterns([]);
    if (online && projects?.length === 0) fetchRecipes({per_page:6,sort:'created_desc'})
      .then((answer:{recipes:typeof patterns}) => { if(current)setPatterns(answer.recipes); })
      .catch(() => undefined);
    return () => { current = false; };
  }, [online, projects]);

  const matches = (project: ProjectSummary, wanted: Filter) =>
    wanted === 'all' || (wanted === 'open' ? !isEnded(project.status) : project.status === wanted);
  const shown = projects?.filter(project => matches(project, filter)) ?? [];
  const label = (item: Filter) => t(item === 'open' ? 'projectsOpen' : item === 'all' ? 'projectsAll' : `project_${item}`);
  const counts = new Map(FILTERS.map(item => [item, projects?.filter(project => matches(project, item)).length]));

  // On a phone the filter is one labelled choice and the introduction steps aside, so the projects come first.
  return (
    <div className="projects-page projects-list">
      <header className="projects-head">
        <div>
          <StudioHeading>{t('tabProjects')}</StudioHeading>
          <p className="projects-intro">{t('projectsIntro')}</p>
        </div>
        <button type="button" className="project-button project-button--main" disabled={!online} title={online ? undefined : t('needsConnection')} onClick={() => { setPattern(undefined); setCreating(true); }}>
          <Plus size={18} /> {t('projectNew')}
        </button>
      </header>
      <Upcoming onOpen={onOpen} />
      {/* ST-164: what is still to buy, beside the reminders, where Social's side panel used to say it. It is one line
          when the list is clear, so it never pushes the projects away. */}
      <ShoppingSummary onOpen={onShopping} />
      <div className="projects-filter" role="group" aria-label={t('projectsFilter')}>
        {FILTERS.map(item => (
          <button type="button" key={item} aria-pressed={filter === item} onClick={() => setFilter(item)}>
            {label(item)}{projects && <small>{counts.get(item)}</small>}
          </button>
        ))}
      </div>
      <label className="projects-filter-select">
        <span>{t('projectsFilter')}</span>
        <select value={filter} onChange={event => setFilter(event.target.value as Filter)} data-projects-filter>
          {FILTERS.map(item => <option key={item} value={item}>{label(item)}{projects ? ` (${counts.get(item)})` : ''}</option>)}
        </select>
      </label>
      {local && <p className="project-note">{t('projectsOffline')}</p>}
      {projects && !local && <LeftBehind projects={projects} onOpen={onOpen} />}
      {failed && (
        <p className="project-error" role="alert">{t('projectsLoadFailed')} <button type="button" onClick={load}>{t('saveRetryNow')}</button></p>
      )}
      {projects && shown.length === 0 && (
        <div className={`projects-empty${projects.length===0 && patterns.length ? ' projects-empty--patterns' : ''}`}>
          <p>{t(local ? 'projectsNoneOffline' : 'projectsNone')}</p>
        </div>
      )}
      {projects?.length === 0 && patterns.length > 0 && <section className="project-patterns" data-project-patterns>
        <h2>{t('projectsFromPatterns')}</h2>
        <p className="project-hint">{t('projectsPickPattern')}</p>
        <div className="project-pattern-grid">{patterns.map(item => <button type="button" key={item.id} className="project-pattern-pick"
          data-project-pattern={item.id} onClick={() => {setPattern(item);setCreating(true);}}>
          {item.thumbnail_path ? <img src={thumbnailUrl(item.id, item.thumbnail_version)} alt="" loading="lazy"/> : <span className="project-pattern-placeholder" aria-hidden="true">🧶</span>}
          <span>{item.title.replace(/_/g, ' ')}</span>
        </button>)}</div>
      </section>}
      <div className="projects-grid">
        {shown.map(project => <ProjectCard key={project.id} project={project} onOpen={onOpen} />)}
      </div>
      {creating && <NewProjectDialog pattern={pattern} onClose={() => setCreating(false)} onCreated={project => onOpen(project.id)} />}
    </div>
  );
}
