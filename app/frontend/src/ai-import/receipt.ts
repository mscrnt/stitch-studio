import {browserStorage} from '../utils/preview.mjs';
import type {Visit} from '../offline/visit.ts';

type Store=Pick<Storage,'getItem'|'setItem'|'removeItem'>;
const DAYS=7*24*60*60*1000;
export const receiptKey=(visit:Visit,recipe:string,source:string|null)=>
  visit.user&&visit.library&&source?'stitch-import-help:'+[visit.user,visit.library,recipe,source].map(encodeURIComponent).join(':'):null;

/** Only a navigation pointer; content, permissions and job state stay on the server. */
export function readReceipt(store:Store,key:string|null,now=Date.now()):string|null{
  if(!key)return null;
  try{
    const row=JSON.parse(store.getItem(key)??'null');
    if(row?.v===1&&typeof row.id==='string'&&row.id.length<=100&&Number.isFinite(row.until)&&row.until>now)return row.id;
    store.removeItem(key);
  }catch{/* A blocked store must not stop importing. */}
  return null;
}
export function readReceiptDraft(store:Store,key:string|null,now=Date.now()):string|null{
  if(!readReceipt(store,key,now)||!key)return null;
  try{const draft=JSON.parse(store.getItem(key)??'null')?.draft;return typeof draft==='string'&&draft.length<=100?draft:null;}catch{return null;}
}
export function saveReceipt(store:Store,key:string|null,id:string,now=Date.now(),draft:string|null=null):void{
  if(!key)return;
  try{store.setItem(key,JSON.stringify({v:1,id,draft,until:now+DAYS}));}catch{/* The server's usage list still retains the job. */}
}
export function storedReceipt(key:string|null):{id:string;draft:string|null}|null{
  try{const id=readReceipt(browserStorage(),key);return id?{id,draft:readReceiptDraft(browserStorage(),key)}:null;}catch{return null;}
}
export function rememberReceipt(key:string|null,id:string,draft:string|null=null):void{
  try{saveReceipt(browserStorage(),key,id,Date.now(),draft);}catch{/* A private/blocked browser can still import. */}
}
