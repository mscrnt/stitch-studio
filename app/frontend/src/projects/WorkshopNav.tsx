import { BookOpen, Boxes, FolderHeart, Wrench } from 'lucide-react';
import { useApp } from './app.ts';
import { isShown, usePreferences } from './preferences.ts';
import { workshopSection } from './navigationModel.ts';
import './workshop.css';

export default function WorkshopNav({view,onNavigate}:{view:string;onNavigate:(view:string)=>void}) {
  const {t,visit}=useApp();const {preferences}=usePreferences(visit);const selected=workshopSection(view);
  const sections=[{key:'projects',label:'tabProjects',icon:FolderHeart},{key:'recipes',label:'tabRecipes',icon:BookOpen},
    {key:'inventory',label:'tabInventory',icon:Boxes},{key:'calculators',label:'toolNavLabel',icon:Wrench}];
  return <div className="workshop-navigation" data-workshop>
    <p className="workshop-kicker">{t('navWorkshop')}</p>
    <nav className="workshop-tabs" aria-label={t('navWorkshop')}>
      {sections.filter(item=>item.key==='calculators'||isShown(preferences,item.key)||selected===item.key).map(({key,label,icon:Icon})=>
        <button type="button" key={key} className="project-button" data-workshop-section={key} aria-current={selected===key?'page':undefined} onClick={()=>onNavigate(key)}><Icon size={18}/>{t(label)}</button>)}
    </nav>
    {selected==='recipes'&&<nav className="pattern-tabs" aria-label={t('tabRecipes')}>
      <button type="button" className="project-button" data-pattern-tab="mine" aria-current={view==='recipes'?'page':undefined} onClick={()=>onNavigate('recipes')}>{t('patternsMine')}</button>
      <button type="button" className="project-button" data-pattern-tab="community" aria-current={view==='community'?'page':undefined} onClick={()=>onNavigate('community')}>{t('communityTitle')}</button>
    </nav>}
  </div>;
}
