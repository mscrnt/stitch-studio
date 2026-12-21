import {request} from '../projects/api.ts';
import type {ImportGuide} from './importGuide.ts';

export const readGuide=(draft:string)=>request<ImportGuide>('GET',`/native-drafts/${encodeURIComponent(draft)}/guide`);
export const readGuideRoles=(draft:string)=>request<{version:number;document_sha256:string;references:string[]}>('GET',`/native-drafts/${encodeURIComponent(draft)}/guide/roles`);
export const saveGuide=(draft:string,value:ImportGuide)=>request<ImportGuide>('PUT',`/native-drafts/${encodeURIComponent(draft)}/guide`,
  {version:value.version,stage:value.stage,title:value.title,details:value.details,base:value.base});
