import {request} from '../projects/api.ts';
export interface PatternFolder {id:string;name:string;version:number;count:number}
const at=encodeURIComponent;
export const folders=()=>request<{folders:PatternFolder[]}>('GET','/pattern-folders').then(answer=>answer.folders);
export const createFolder=(id:string,name:string)=>request<PatternFolder>('POST','/pattern-folders',{id,name});
export const renameFolder=(folder:PatternFolder,name:string)=>request<PatternFolder>('PUT',`/pattern-folders/${at(folder.id)}`,{version:folder.version,name});
export const deleteFolder=(folder:PatternFolder)=>request('DELETE',`/pattern-folders/${at(folder.id)}`,{version:folder.version});
export const movePatterns=(ids:string[],folder:string|null)=>request('POST','/pattern-folders/move',{recipe_ids:ids,folder_id:folder});
/** ST-187: patterns others share with one, into one of one's own folders, or out of any (null). */
export const moveShared=(ids:string[],folder:string|null)=>request('POST','/pattern-folders/move',{share_ids:ids,folder_id:folder});
export const selectedPatterns=(ids:string[])=>request<{patterns:{id:string;title:string}[]}>('POST','/pattern-folders/selected',{recipe_ids:ids}).then(answer=>answer.patterns);
