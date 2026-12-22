import { BookOpen, Boxes, FolderHeart, Wrench } from 'lucide-react';
import { useApp } from './app.ts';
import { isShown, usePreferences } from './preferences.ts';
import { PATTERN_COLLECTIONS, workshopSection } from './navigationModel.ts';
import './workshop.css';

/** Where one is in the Workshop. Wide screens show buttons; a phone shows the same choices as one compact row of
 * selects, so the patterns themselves fit on the first screen. */
export default function WorkshopNav({view,onNavigate}:{view:string;onNavigate:(view:string)=>void}) {
  const {t,visit}=useApp();const {preferences}=usePreferences(visit);const selected=workshopSection(view);
  const sections=[{key:'projects',label:'tabProjects',icon:FolderHeart},{key:'recipes',label:'tabRecipes',icon:BookOpen},
    {key:'inventory',label:'tabInventory',icon:Boxes},{key:'calculators',label:'toolNavLabel',icon:Wrench}]
    .filter(item=>item.key==='calculators'||isShown(preferences,item.key)||selected===item.key);
  const collections=PATTERN_COLLECTIONS.map(key=>({key,label:key==='recipes'?'patternsMine':key==='sharedPatterns'?'patternsShared':'communityTitle'}));
  return <div className="workshop-navigation" data-workshop>
    <p className="workshop-kicker">{t('navWorkshop')}</p>
    <nav className="workshop-tabs" aria-label={t('navWorkshop')}>
      {sections.map(({key,label,icon:Icon})=>
        <button type="button" key={key} className="project-button" data-workshop-section={key} aria-current={selected===key?'page':undefined} onClick={()=>onNavigate(key)}><Icon size={18}/>{t(label)}</button>)}
    </nav>
    {/* On a phone the two choices are one row of selects. Their names are there for anybody who listens, and take no
      * room from the patterns themselves. */}
    <div className="workshop-selects" data-workshop-selects>
      <label><span className="visually-hidden">{t('workshopSection')}</span>
        <select value={selected} onChange={event=>onNavigate(event.target.value)} data-workshop-select>
          {sections.map(({key,label})=><option key={key} value={key}>{t(label)}</option>)}
        </select></label>
      {selected==='recipes'&&<label><span className="visually-hidden">{t('patternCollection')}</span>
        <select value={view} onChange={event=>onNavigate(event.target.value)} data-pattern-select>
          {collections.map(({key,label})=><option key={key} value={key}>{t(label)}</option>)}
        </select></label>}
    </div>
    {selected==='recipes'&&<nav className="pattern-tabs" aria-label={t('patternCollection')}>
      {collections.map(({key,label})=><button type="button" key={key} className="project-button" data-pattern-tab={key==='recipes'?'mine':key==='sharedPatterns'?'shared':'community'}
        aria-current={view===key?'page':undefined} onClick={()=>onNavigate(key)}>{t(label)}</button>)}
    </nav>}
  </div>;
}
