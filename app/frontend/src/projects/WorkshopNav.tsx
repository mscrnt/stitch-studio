import { useEffect, useState } from 'react';
import { Boxes, FilePlus2, FolderHeart, PlayCircle, Wrench } from 'lucide-react';
import { useApp } from './app.ts';
import { isShown, usePreferences } from './preferences.ts';
import { PATTERN_COLLECTIONS, workshopSection } from './navigationModel.ts';
import { browseProjects } from './api.ts';
import { isEnded, type ProjectSummary } from './types.ts';
import { fill } from './text.ts';
import { isCurrent } from '../offline/visit.ts';
import { useStatus } from '../offline/Offline.tsx';
import './workshop.css';

/**
 * ST-159: where one is in My Library: one's own patterns, Shared or Community. The three choices are there
 * once, as buttons on a wide screen and as one select on a phone, so the patterns themselves fit on the first screen.
 */
export function LibraryNav({view,onNavigate}:{view:string;onNavigate:(view:string)=>void}) {
  const {t}=useApp();
  // ST-164: Shared holds what is shared with one and by one, both kinds (sharing/SharedPage.tsx).
  const collections=PATTERN_COLLECTIONS.map(key=>({key,label:key==='recipes'?'patternsMine':key==='sharedPatterns'?'navShared':'communityTitle'}));
  return <div className="workshop-navigation" data-workshop="library">
    <p className="workshop-kicker">{t('navWorkshop')}</p>
    <nav className="pattern-tabs" aria-label={t('patternCollection')}>
      {collections.map(({key,label})=><button type="button" key={key} className="project-button" data-pattern-tab={key==='recipes'?'mine':key==='sharedPatterns'?'shared':'community'}
        aria-current={view===key?'page':undefined} onClick={()=>onNavigate(key)}>{t(label)}</button>)}
    </nav>
    <div className="workshop-selects" data-workshop-selects>
      <label><span className="visually-hidden">{t('patternCollection')}</span>
        <select value={view} onChange={event=>onNavigate(event.target.value)} data-pattern-select>
          {collections.map(({key,label})=><option key={key} value={key}>{t(label)}</option>)}
        </select></label>
    </div>
  </div>;
}

/**
 * ST-164: the project this person is working on, for the Continue button. Only their own and only the open ones, from
 * the server (or the copies kept on this device), never from a browser's memory of somebody else. A late answer of a
 * visit that ended is dropped. When nothing can be loaded there is no project, and so no button: no error is shown
 * here, since Projects itself says what went wrong.
 */
function useLatestProject(): ProjectSummary | null {
  const {visit}=useApp();const {online}=useStatus();
  const [projects,setProjects]=useState<ProjectSummary[]|null>(null);
  useEffect(()=>{
    let alive=true;setProjects(null);
    browseProjects().then(answer=>{if(alive&&isCurrent(visit))setProjects(answer.projects);},()=>undefined);
    return ()=>{alive=false;};
  },[visit,online]);
  return projects?.find(project=>!isEnded(project.status))??null;
}

/**
 * Where one is in My Studio: Projects, the stash (with its shopping list and yarn database) and the tools, last. A
 * section the person hid is left out unless it is open now. Making a pattern from scratch starts here too, in the
 * same form as anywhere else.
 * ST-164: the work carries on from here. Continue opens the project's workbench itself, from any section of My Studio,
 * so it works for somebody who hid Projects; their choice stays as it is.
 */
export function StudioNav({view,onNavigate,onCreate,onOpenProject}:{view:string;onNavigate:(view:string)=>void;onCreate:()=>void;onOpenProject:(id:string)=>void}) {
  const {t,visit}=useApp();const {preferences}=usePreferences(visit);const selected=workshopSection(view);
  const latest=useLatestProject();
  const sections=[{key:'projects',label:'tabProjects',icon:FolderHeart},{key:'inventory',label:'tabInventory',icon:Boxes},
    {key:'calculators',label:'toolNavLabel',icon:Wrench}]
    .filter(item=>item.key==='calculators'||isShown(preferences,item.key)||selected===item.key);
  return <div className="workshop-navigation" data-workshop="studio">
    <p className="workshop-kicker">{t('navStudio')}</p>
    <div className="workshop-row">
      <nav className="workshop-tabs" aria-label={t('navStudio')}>
        {sections.map(({key,label,icon:Icon})=>
          <button type="button" key={key} className="project-button" data-workshop-section={key} aria-current={selected===key?'page':undefined} onClick={()=>onNavigate(key)}><Icon size={18}/>{t(label)}</button>)}
      </nav>
      <div className="workshop-selects" data-workshop-selects>
        <label><span className="visually-hidden">{t('studioSection')}</span>
          <select value={selected} onChange={event=>onNavigate(event.target.value)} data-workshop-select>
            {sections.map(({key,label})=><option key={key} value={key}>{t(label)}</option>)}
          </select></label>
      </div>
      <button type="button" className="project-button workshop-create" data-studio-create onClick={onCreate}><FilePlus2 size={18}/><span>{t('studioCreatePattern')}</span></button>
      {latest&&<button type="button" className="project-button workshop-continue" data-studio-continue
        aria-label={fill(t('studioContinueProject'),{name:latest.name})} onClick={()=>onOpenProject(latest.id)}>
        <PlayCircle size={18}/><span>{fill(t('studioContinue'),{name:latest.name})}</span></button>}
    </div>
  </div>;
}
