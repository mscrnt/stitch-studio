import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { ChevronDown, PlayCircle } from 'lucide-react';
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
/**
 * ST-171: where one is in My Studio, for the heading that chooses between its sections (StudioHeading), as My Library's
 * does. The heading also offers the Pattern Editor, which is no place: choosing it asks App to show the ways into the
 * existing editor (write, import or edit one's own pattern), and the heading stays on the section one is in.
 */
export const StudioPlace = createContext<{ view: string; onNavigate: (view: string) => void; onPatternEditor: () => void } | null>(null);
/** The value of the Pattern Editor in the Studio heading's choice. Never a view, a start page or anything saved. */
export const PATTERN_EDITOR = 'pattern-editor';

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
/**
 * A select is as wide as its longest option; a heading's choice is as wide as the name it shows, in the heading's own
 * font, so its chevron sits right after the name and a phone row wraps only when that name needs it (workshop.css).
 */
function useNameWidth(shown: string | undefined) {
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
  },[shown]);
  return {select,probe,wide};
}

export function LibraryHeading({ as: Tag = 'h1', className, children }: { as?: 'h1' | 'h2'; className?: string; children: ReactNode }) {
  const {t}=useApp();
  const place=useContext(LibraryPlace);
  const member=useRavelryMember(Boolean(place));
  const {select,probe,wide}=useNameWidth(place?.view);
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

/** ST-171: the sections of My Studio, in order; a section the person hid is left out unless it is open now. */
const STUDIO_SECTIONS=[{key:'projects',label:'tabProjects'},{key:'inventory',label:'tabInventory'},{key:'calculators',label:'toolNavLabel'}];

/**
 * ST-171, by the owner's choice: a My Studio page's own heading is the choice between its sections (Projects, Stash,
 * Tools), as My Library's heading chooses its collection, and it offers the Pattern Editor before Tools, which stays last
 * (Codex design review). Heard as the section's
 * name, a heading, with the choice beside it named for what it chooses (Studio section); drawn as one. Outside My Studio,
 * or with no place given, it is the page's plain heading.
 */
export function StudioHeading({ as: Tag = 'h1', className, children }: { as?: 'h1' | 'h2'; className?: string; children: ReactNode }) {
  const {t,visit}=useApp();const {preferences}=usePreferences(visit);
  const place=useContext(StudioPlace);
  const selected=place?workshopSection(place.view):'';
  const {select,probe,wide}=useNameWidth(selected);
  const sections=STUDIO_SECTIONS.filter(item=>item.key==='calculators'||isShown(preferences,item.key)||selected===item.key);
  const current=sections.find(({key})=>key===selected);
  if (!place || !current) return <Tag className={className}>{children}</Tag>;
  return <>
    <Tag className="visually-hidden" data-studio-heading>{t(current.label)}</Tag>
    <Tag role="none" className={`library-title${className ? ` ${className}` : ''}`} data-workshop="studio">
      <label className="library-title-choice">
        <span className="visually-hidden">{t('studioSection')}</span>
        <select ref={select} value={selected} aria-label={t('studioSection')} data-workshop-select
          onChange={event=>{ if(event.target.value===PATTERN_EDITOR){ event.target.value=selected; place.onPatternEditor(); } else place.onNavigate(event.target.value); }}
          style={wide?{width:`${wide}px`}:undefined}>
          {sections.filter(({key})=>key!=='calculators').map(({key,label})=><option key={key} value={key}>{t(label)}</option>)}
          <option value={PATTERN_EDITOR} data-pattern-editor-choice>{t('studioPatternEditor')}</option>
          <option value="calculators">{t('toolNavLabel')}</option>
        </select>
        <ChevronDown className="library-title-chevron" size={22} aria-hidden="true" />
      </label>
      <span ref={probe} className="library-title-measure" aria-hidden="true">{t(current.label)}</span>
    </Tag>
  </>;
}

/**
 * ST-164: the work carries on from My Studio. Continue opens the project's workbench itself, from any section of My
 * Studio, so it works for somebody who hid Projects; their choice stays as it is. ST-171: the sections are chosen in each
 * page's heading (StudioHeading) and the Pattern Editor is offered there too, so this row holds Continue alone, and only
 * when there is a project to continue.
 */
export function StudioNav({onOpenProject}:{onOpenProject:(id:string)=>void}) {
  const {t}=useApp();
  const latest=useLatestProject();
  if(!latest)return null;
  return <div className="workshop-navigation workshop-navigation--continue" data-studio-continue-row>
    <button type="button" className="project-button workshop-continue" data-studio-continue
      aria-label={fill(t('studioContinueProject'),{name:latest.name})} onClick={()=>onOpenProject(latest.id)}>
      <PlayCircle size={18}/><span>{fill(t('studioContinue'),{name:latest.name})}</span></button>
  </div>;
}
