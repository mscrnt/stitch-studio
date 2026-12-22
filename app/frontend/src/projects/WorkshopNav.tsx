import { Boxes, FilePlus2, FolderHeart, Wrench } from 'lucide-react';
import { useApp } from './app.ts';
import { isShown, usePreferences } from './preferences.ts';
import { PATTERN_COLLECTIONS, workshopSection } from './navigationModel.ts';
import './workshop.css';

/**
 * ST-159: where one is in My Library: one's own patterns, Shared with me or Community. The three choices are there
 * once, as buttons on a wide screen and as one select on a phone, so the patterns themselves fit on the first screen.
 */
export function LibraryNav({view,onNavigate}:{view:string;onNavigate:(view:string)=>void}) {
  const {t}=useApp();
  const collections=PATTERN_COLLECTIONS.map(key=>({key,label:key==='recipes'?'patternsMine':key==='sharedPatterns'?'patternsShared':'communityTitle'}));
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
 * Where one is in My Studio: Projects, the stash (with its shopping list and yarn database) and the tools, last. A
 * section the person hid is left out unless it is open now. Making a pattern from scratch starts here too, in the
 * same form as anywhere else.
 */
export function StudioNav({view,onNavigate,onCreate}:{view:string;onNavigate:(view:string)=>void;onCreate:()=>void}) {
  const {t,visit}=useApp();const {preferences}=usePreferences(visit);const selected=workshopSection(view);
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
    </div>
  </div>;
}
