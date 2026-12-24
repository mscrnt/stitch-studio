import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { Boxes, ChevronDown, FilePlus2, FolderHeart, PlayCircle, Wrench } from 'lucide-react';
import { useApp } from './app.ts';
import { isShown, usePreferences } from './preferences.ts';
import { PATTERN_COLLECTIONS, workshopSection } from './navigationModel.ts';
import { browseProjects, request } from './api.ts';
import { isEnded, type ProjectSummary } from './types.ts';
import { fill } from './text.ts';
import { isCurrent } from '../offline/visit.ts';
import { useStatus } from '../offline/Offline.tsx';
import './workshop.css';

/**
 * ST-159: where one is in My Library: one's own patterns, Shared or Community.
 * ST-165, by the owner's choice: the page's own heading is the choice between the three, on every screen, beside its
 * main action (Add pattern on My patterns). The heading says where one is and opens the other two, so there is no
 * second row of tabs or selects above the page. App puts the place here (LibraryPlace); a page outside My Library, or
 * with no place given, shows its plain heading.
 */
export const LibraryPlace = createContext<{ view: string; onNavigate: (view: string) => void } | null>(null);

/** Whether this member has their own Ravelry connection (or one to make again), so that My Library offers their Ravelry
 * favourites. Asked of this server only, never of Ravelry; without an answer the collection is not offered. */
function useRavelryMember(asked: boolean): boolean {
  const {visit}=useApp();
  const [member,setMember]=useState(false);
  useEffect(()=>{
    let alive=true;setMember(false);
    if(asked)request<{connected?:boolean;reconnect?:boolean}>('GET','/integrations/ravelry/connection')
      .then(answer=>{if(alive&&isCurrent(visit))setMember(Boolean(answer?.connected||answer?.reconnect));},()=>undefined);
    return ()=>{alive=false;};
  },[visit,asked]);
  return member;
}

/** ST-165: the heading of a My Library page, and in My Library the choice between its collections.
 *
 * The heading stays a heading of the place one is in and nothing else: a screen reader reads "My patterns, heading",
 * never the list of the other places as part of it. The choice beside it is a select of its own, named for what it
 * chooses (Pattern collection). Both are drawn as one: the visible heading-sized box holds the select and is no
 * heading itself (role none), while the heading is kept for assistive technology alone. */
export function LibraryHeading({ as: Tag = 'h1', className, children }: { as?: 'h1' | 'h2'; className?: string; children: ReactNode }) {
  const {t}=useApp();
  const place=useContext(LibraryPlace);
  const member=useRavelryMember(Boolean(place));
  // A select is as wide as its longest option; this one is as wide as the collection it shows, in the heading's own
  // font, so its chevron sits right after the name and a phone row wraps only when that name needs it (workshop.css).
  const select=useRef<HTMLSelectElement>(null),probe=useRef<HTMLSpanElement>(null);
  const [wide,setWide]=useState<number>();
  useLayoutEffect(()=>{
    const box=select.current,name=probe.current;
    if(!box||!name)return undefined;
    const measure=()=>{
      // In the select's own font; a select draws its text in a box a little narrower than its own, hence the slack.
      const style=getComputedStyle(box);
      name.style.font=style.font;name.style.letterSpacing=style.letterSpacing;
      setWide(Math.ceil(name.getBoundingClientRect().width+parseFloat(style.paddingLeft)+parseFloat(style.paddingRight))+14);
    };
    measure();
    const watch=new ResizeObserver(measure);   // the font arriving
    watch.observe(name);
    window.addEventListener('resize',measure);   // the heading's size changing with the screen
    return()=>{watch.disconnect();window.removeEventListener('resize',measure);};
  },[place?.view]);
  if (!place || !(PATTERN_COLLECTIONS as readonly string[]).includes(place.view)) return <Tag className={className}>{children}</Tag>;
  // ST-164: Shared holds what is shared with one and by one, both kinds (sharing/SharedPage.tsx).
  // The Ravelry favourites and (ST-169) library PDFs only with one's own connection, or while one is there.
  const ravelry=(key:string)=>key==='ravelryFavorites'||key==='ravelryLibrary';
  const collections=PATTERN_COLLECTIONS.filter(key=>!ravelry(key)||member||place.view===key)
    .map(key=>({key,label:key==='recipes'?'patternsMine':key==='sharedPatterns'?'navShared':key==='ravelryFavorites'?'ravelrySavedTitle'
      :key==='ravelryLibrary'?'ravelryLibraryTitle':'communityTitle'}));
  // The heading heard is the collection's name as the choice shows it, so what is read and what is seen are the same.
  const current=collections.find(({key})=>key===place.view)!;
  return <>
    <Tag className="visually-hidden" data-library-heading>{t(current.label)}</Tag>
    <Tag role="none" className={`library-title${className ? ` ${className}` : ''}`} data-workshop="library">
      <label className="library-title-choice">
        <span className="visually-hidden">{t('patternCollection')}</span>
        <select ref={select} value={place.view} onChange={event=>place.onNavigate(event.target.value)} aria-label={t('patternCollection')}
          style={wide?{width:`${wide}px`}:undefined} data-pattern-select>
          {collections.map(({key,label})=><option key={key} value={key}>{t(label)}</option>)}
        </select>
        <ChevronDown className="library-title-chevron" size={22} aria-hidden="true" />
      </label>
      <span ref={probe} className="library-title-measure" aria-hidden="true">{t(current.label)}</span>
    </Tag>
  </>;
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
