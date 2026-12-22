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
import { STUDIO_ENTRY } from '../projects/navigationModel.ts';
import ScrollChrome from '../components/ScrollChrome.tsx';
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
  // ST-158: the feed puts its way to write a post here, beside Import pattern; the feed keeps the composer.
  const [postSlot, setPostSlot] = useState(null);
  // Feed and Shared ride in the same compact bar as the feed's own controls, so Home keeps one row of chrome, not two.
  const tabs = <nav className="segmented home-tabs" aria-label={t('navHome')}>
    <button type="button" data-home-tab="feed" aria-current={view!=='shared'?'page':undefined} onClick={()=>onNavigate('home')}><span>{t('homeFeed')}</span></button>
    <button type="button" data-home-tab="shared" aria-current={view==='shared'?'page':undefined} onClick={()=>onNavigate('shared')}><span>{t('navShared')}</span></button>
  </nav>;
  return <div className="home-page home-social" data-social-home>
    <header className="projects-head home-head">
      <h1>{t('navHome')}</h1>
      <div className="home-head-actions">
        <button type="button" className="project-button" onClick={onAddRecipe} data-home-import><Plus size={18}/>{t('importRecipe')}</button>
        <span className="home-post-slot" ref={setPostSlot} data-post-slot/>
      </div>
    </header>
    {workQueueDock}
    <div className="home-social-layout">
      <main className="home-feed">
        {view==='shared'
          ? <><ScrollChrome className="home-chrome" label={t('navHome')}>{tabs}</ScrollChrome><SharedPage embedded onOpenRecipe={onOpenRecipe}/></>
          : <TimelinePage embedded includeShares leading={tabs} postSlot={postSlot} onOpenRecipe={onOpenRecipe} onSettings={()=>onNavigate('account')}/>}
      </main>
      <aside className="home-workshop-summary" aria-label={t('navStudio')}>
        {/* ST-159: the latest project, reminders and shopping are the work of My Studio. */}
        <h2>{t('navStudio')}</h2>
        {latest && <ProjectCard project={latest} onOpen={onOpenProject} highlight={t('projectContinue')}/>}
        {failed && <p className="project-hint">{t('projectsLoadFailed')}</p>}
        <button type="button" className="project-button" onClick={()=>onNavigate(STUDIO_ENTRY)}>{t('homeOpenStudio')}</button>
        <Upcoming onOpen={onOpenProject}/>
        <ShoppingSummary quiet onOpen={()=>onNavigate('shopping')}/>
      </aside>
    </div>
  </div>;
}
