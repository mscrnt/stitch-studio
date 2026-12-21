import React, { useEffect, useState } from 'react';
import { Plus } from 'lucide-react';
import { useApp } from '../utils/AppContext';
import { browseProjects } from '../projects/api';
import { isCurrent } from '../offline/visit.ts';
import { useStatus } from '../offline/Offline';
import ProjectCard from '../projects/ProjectCard';
import Upcoming from '../projects/Upcoming';
import ShoppingSummary from '../stash/ShoppingSummary.tsx';
import TimelinePage from '../social/TimelinePage.tsx';
import SharedPage from '../sharing/SharedPage.tsx';
import { isEnded } from '../projects/types';
import './HomePage.css';

/** Social Home, with the person's own current work always one click away. */
export default function HomePage({ view='home', onOpenRecipe, onOpenProject, onNavigate, onAddRecipe, workQueueDock }) {
  const { t, visit } = useApp();
  const { online } = useStatus();
  const [projects, setProjects] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let alive = true; setProjects(null); setFailed(false);
    browseProjects().then(answer => {
      if (alive && isCurrent(visit)) setProjects(answer.projects);
    }, () => { if (alive && isCurrent(visit)) setFailed(true); });
    return () => { alive = false; };
  }, [visit, online]);
  const latest = projects?.find(project => !isEnded(project.status));
  return <div className="home-page home-social" data-social-home>
    <header className="projects-head">
      <div><h1>{t('navHome')}</h1><p>{t('homeSocialIntro')}</p></div>
      <button type="button" className="project-button" onClick={onAddRecipe}><Plus size={18}/>{t('importRecipe')}</button>
    </header>
    {workQueueDock}
    <nav className="shared-tabs" aria-label={t('navHome')}>
      <button type="button" className="project-button" data-home-tab="feed" aria-current={view!=='shared'?'page':undefined} onClick={()=>onNavigate('home')}>{t('homeFeed')}</button>
      <button type="button" className="project-button" data-home-tab="shared" aria-current={view==='shared'?'page':undefined} onClick={()=>onNavigate('shared')}>{t('navShared')}</button>
    </nav>
    <div className="home-social-layout">
      <main className="home-feed">
        {view==='shared' ? <SharedPage embedded onOpenRecipe={onOpenRecipe}/> :
          <TimelinePage embedded includeShares onOpenRecipe={onOpenRecipe} onSettings={()=>onNavigate('account')}/>}
      </main>
      <aside className="home-workshop-summary" aria-label={t('navWorkshop')}>
        <h2>{t('navWorkshop')}</h2>
        {latest && <ProjectCard project={latest} onOpen={onOpenProject} highlight={t('projectContinue')}/>}
        {failed && <p className="project-hint">{t('projectsLoadFailed')}</p>}
        <button type="button" className="project-button" onClick={()=>onNavigate('projects')}>{t('homeOpenWorkshop')}</button>
        <Upcoming onOpen={onOpenProject}/>
        <ShoppingSummary onOpen={()=>onNavigate('shopping')}/>
      </aside>
    </div>
  </div>;
}
