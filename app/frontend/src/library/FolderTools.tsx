import {useEffect,useId,useRef,useState} from 'react';
import {ChevronDown,Folder,FolderCog,Plus,Pencil,Trash2} from 'lucide-react';
import {useApp} from '../projects/app.ts';
import {isCurrent} from '../offline/visit.ts';
import {newId} from '../projects/api.ts';
import {fill} from '../projects/text.ts';
import {Field,FormDialog} from '../stash/parts.tsx';
import {useQuestions} from '../components/dialog.tsx';
import {fetchRecipes} from '../utils/api.js';
import {folders,createFolder,deleteFolder,renameFolder,movePatterns,type PatternFolder} from './folders.ts';
import './folders.css';

/** ST-165: whether the screen is a phone's, as folders.css draws it (max-width 600px). */
function useNarrow(query='(max-width:600px)'){
 const [narrow,setNarrow]=useState(()=>typeof window!=='undefined'&&window.matchMedia(query).matches);
 useEffect(()=>{const media=window.matchMedia(query),change=()=>setNarrow(media.matches);change();media.addEventListener('change',change);return()=>media.removeEventListener('change',change);},[query]);
 return narrow;
}

export default function FolderTools({active,onOpen,selected,onSelection,onChanged,onShare,refreshKey}:{
 active:string;onOpen:(id:string)=>void;selected:Set<string>;onSelection:(ids:Set<string>)=>void;
 onChanged:()=>void;onShare:(mode:'post'|'direct'|'community')=>void;refreshKey:unknown;
}){
 const {t,visit}=useApp(),{ask}=useQuestions();
 const [items,setItems]=useState<PatternFolder[]>([]),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const [manage,setManage]=useState(false),[phoneTools,setPhoneTools]=useState(false),[editing,setEditing]=useState<PatternFolder|null|undefined>(undefined),[moving,setMoving]=useState(false);
 const [name,setName]=useState(''),[destination,setDestination]=useState(''),[members,setMembers]=useState<Record<string,string[]>>({});
 const operation=useRef(newId()),ticket=useRef(0);
 const reload=async()=>{const turn=++ticket.current;try{const result=await folders();if(isCurrent(visit)&&turn===ticket.current)setItems(result);}catch{if(isCurrent(visit))setError(t('projectActionFailed'));}};
 useEffect(()=>{void reload();return()=>{ticket.current++;};},[visit,refreshKey]);
 const run=async(work:()=>Promise<unknown>)=>{setBusy(true);setError('');try{await work();if(isCurrent(visit)){await reload();onChanged();}}catch(problem){if(isCurrent(visit))setError(t((problem as {code?:string}).code==='folder_name_used'?'folderNameUsed':'folderActionFailed'));}finally{if(isCurrent(visit))setBusy(false);}};
 // ST-165: the four things to do with what is selected. A phone has them in one menu (Move or share) so they do not
 // stack up as four wide buttons; opening or closing it changes nothing that is selected.
 const narrow=useNarrow(),menuId=useId(),[menu,setMenu]=useState(false);
 const menuBox=useRef<HTMLDivElement>(null),menuButton=useRef<HTMLButtonElement>(null);
 useEffect(()=>{if(!selected.size)setMenu(false);},[selected.size]);
 useEffect(()=>{
  if(!menu)return undefined;
  const away=(event:PointerEvent)=>{if(!menuBox.current?.contains(event.target as Node))setMenu(false);};
  const key=(event:KeyboardEvent)=>{if(event.key==='Escape'){event.stopPropagation();setMenu(false);menuButton.current?.focus();}};
  document.addEventListener('pointerdown',away,true);document.addEventListener('keydown',key,true);
  return()=>{document.removeEventListener('pointerdown',away,true);document.removeEventListener('keydown',key,true);};
 },[menu]);
 const chosen=(work:()=>void)=>()=>{setMenu(false);work();};
 const actions=<>
  <button type="button" className="btn-secondary" onClick={chosen(()=>{setDestination(active==='@unfiled'?'':active);setMoving(true);})}>{t('folderMove')}</button>
  <button type="button" className="btn-secondary" onClick={chosen(()=>onShare('post'))}>{t('folderPost')}</button>
  <button type="button" className="btn-secondary" onClick={chosen(()=>onShare('direct'))}>{t('folderSend')}</button>
  <button type="button" className="btn-secondary" data-offer-selected onClick={chosen(()=>onShare('community'))}>{t('publishBulkAction')}</button>
 </>;
 const edit=(folder:PatternFolder|null)=>{operation.current=newId();setName(folder?.name??'');setEditing(folder);};
 const save=()=>run(async()=>{if(editing)await renameFolder(editing,name);else await createFolder(operation.current,name);if(isCurrent(visit))setEditing(undefined);});
 const select=async(folder:PatternFolder)=>{
  setBusy(true);setError('');
  try{
   const found=await fetchRecipes({folder:folder.id,per_page:200});if(!isCurrent(visit))return;
   if(found.total>200){setError(t('folderSelectionLimit'));return;}
   const ids=found.recipes.map((row:{id:string})=>row.id),next=new Set(selected);
   const checked=ids.length>0&&ids.every((id:string)=>next.has(id));ids.forEach((id:string)=>checked?next.delete(id):next.add(id));
   setMembers(current=>({...current,[folder.id]:ids}));onSelection(next);
  }catch{if(isCurrent(visit))setError(t('folderActionFailed'));}finally{if(isCurrent(visit))setBusy(false);}
 };
 const folderRows=items.map(folder=><div className="pattern-folder" key={folder.id}>
   <label><input type="checkbox" aria-label={fill(t('folderSelect'),{name:folder.name})} disabled={busy||folder.count===0}
    checked={!!members[folder.id]?.length&&(members[folder.id]??[]).every(id=>selected.has(id))} onChange={()=>void select(folder)}/></label>
   <button type="button" aria-pressed={active===folder.id} onClick={()=>{onOpen(folder.id);setPhoneTools(false);}}><Folder size={19}/><span>{folder.name}</span><small>{folder.count}</small></button>
  </div>);
 return <section className="pattern-folders" aria-label={t('patternFolders')} data-pattern-folders>
  {/* A phone: which folder is shown is a choice in one row with the folder actions; its name is read out, not drawn. */}
  <div className="folder-phone" data-folder-phone>
   <label><span className="visually-hidden">{t('folderChoose')}</span>
    <select value={active} onChange={event=>onOpen(event.target.value)} data-folder-select>
     <option value="">{t('folderAll')}</option><option value="@unfiled">{t('folderUnfiled')}</option>
     {items.map(folder=><option key={folder.id} value={folder.id}>{fill(t('folderOption'),{name:folder.name,n:folder.count})}</option>)}
    </select></label>
   <button type="button" className="btn-secondary" onClick={()=>setPhoneTools(true)} data-folder-actions><FolderCog size={16}/>{t('folderActions')}</button>
  </div>
  <div className="pattern-folder-toolbar folder-wide">
   <button type="button" className="btn-secondary" aria-pressed={!active} onClick={()=>onOpen('')}>{t('folderAll')}</button>
   <button type="button" className="btn-secondary" aria-pressed={active==='@unfiled'} onClick={()=>onOpen('@unfiled')}>{t('folderUnfiled')}</button>
   <button type="button" className="btn-secondary" onClick={()=>edit(null)}><Plus size={16}/>{t('folderNew')}</button>
   {items.length>0&&<button type="button" className="btn-secondary" onClick={()=>setManage(true)}>{t('folderManage')}</button>}
  </div>
  {items.length>0&&<div className="pattern-folder-list folder-wide">{folderRows}</div>}
  {phoneTools&&<FormDialog title={t('folderActions')} t={t} busy={busy} error={error} onClose={()=>setPhoneTools(false)}>
   <div className="household-actions">
    <button type="button" className="btn-secondary" onClick={()=>{setPhoneTools(false);edit(null);}}><Plus size={16}/>{t('folderNew')}</button>
    {items.length>0&&<button type="button" className="btn-secondary" onClick={()=>{setPhoneTools(false);setManage(true);}}>{t('folderManage')}</button>}
   </div>
   {items.length>0&&<><p className="project-hint">{t('folderSelectHint')}</p><div className="pattern-folder-list pattern-folder-list--dialog">{folderRows}</div></>}
  </FormDialog>}
  {selected.size>0&&<div className="pattern-folder-toolbar" data-pattern-selection>
   {narrow?<div className="selection-menu" ref={menuBox}>
    <button type="button" className="btn-secondary selection-menu-button" ref={menuButton} aria-expanded={menu} aria-controls={menuId}
     onClick={()=>setMenu(open=>!open)} data-selection-menu>{t('folderSelectionMenu')}<ChevronDown size={18} aria-hidden="true"/></button>
    {menu&&<div id={menuId} className="selection-menu-list" role="group" aria-label={t('folderSelectionMenu')} data-selection-menu-list>{actions}</div>}
   </div>:actions}
  </div>}
  {error&&<p className="project-error" role="alert">{error}</p>}
  {editing!==undefined&&<FormDialog title={t(editing?'folderRename':'folderNew')} action={t('saveChanges')} t={t} busy={busy} error={error}
   dirty={name!==(editing?.name??'')} disabled={!name.trim()} onSubmit={save} onClose={()=>setEditing(undefined)}>
   <Field label={t('folderName')}><input autoFocus value={name} maxLength={80} onChange={event=>{setName(event.target.value);operation.current=newId();}}/></Field>
  </FormDialog>}
  {manage&&<FormDialog title={t('folderManage')} t={t} busy={busy} error={error} onClose={()=>setManage(false)}>
   <p>{t('folderDeleteHint')}</p><div className="folder-manage-list">{items.map(folder=><div key={folder.id}><span>{folder.name}</span>
    <button type="button" className="project-button" aria-label={fill(t('folderRenameNamed'),{name:folder.name})} onClick={()=>edit(folder)}><Pencil size={17}/>{t('folderRename')}</button>
    <button type="button" className="project-button" aria-label={fill(t('folderDeleteNamed'),{name:folder.name})} disabled={busy} onClick={()=>void (async()=>{
     if(await ask({text:fill(t('folderDeleteConfirm'),{name:folder.name})}))await run(async()=>{await deleteFolder(folder);if(active===folder.id&&isCurrent(visit))onOpen('');});
    })()}><Trash2 size={17}/>{t('delete')}</button></div>)}</div>
  </FormDialog>}
  {moving&&<FormDialog title={t('folderMove')} action={t('folderMove')} t={t} busy={busy} error={error} onClose={()=>setMoving(false)} onSubmit={()=>void run(async()=>{
   await movePatterns([...selected],destination||null);if(isCurrent(visit)){setMoving(false);onSelection(new Set());}
  })}>
   <Field label={t('patternFolders')}><select value={destination} onChange={event=>setDestination(event.target.value)}><option value="">{t('folderUnfiled')}</option>{items.map(folder=><option value={folder.id} key={folder.id}>{folder.name}</option>)}</select></Field>
  </FormDialog>}
 </section>;
}
