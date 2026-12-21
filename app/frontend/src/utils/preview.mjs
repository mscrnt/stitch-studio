// A preview never reads or writes the normal browser's account/work storage.
export const previewMode=globalThis.location?.pathname==='/admin-preview.html';
const KEY='stitch_admin_preview';
let state=null;
if(previewMode){
 try{
  const fragment=new URLSearchParams(location.hash.slice(1));
  if(fragment.has('token')){
   const token=fragment.get('token'),id=fragment.get('id');
   if(/^preview\.[A-Za-z0-9_-]{30,100}$/.test(token??'')&&/^[a-f0-9-]{36}$/.test(id??'')){
    state={token,id};sessionStorage.setItem(KEY,JSON.stringify(state));
   }
  }else state=JSON.parse(sessionStorage.getItem(KEY)??'null');
 }catch{/* A blocked tab store can still use a fresh credential in memory. */}
 if(!state||!/^preview\.[A-Za-z0-9_-]{30,100}$/.test(state.token??'')||!/^[a-f0-9-]{36}$/.test(state.id??''))state=null;
 history.replaceState(null,'','/admin-preview.html');
}
export const previewToken=()=>previewMode?(state?.token??'preview.invalid'):'';
export const previewDatabase=previewMode?'stitch-preview-'+crypto.randomUUID():null;
export function previewUrl(path){
 if(!previewMode)return path;
 const url=new URL(path,location.origin);
 if(url.origin===location.origin&&url.pathname.startsWith('/api/'))url.searchParams.set('token',previewToken());
 return url.origin===location.origin?url.pathname+url.search+url.hash:path;
}
export function clearPreview(){
 state=null;try{sessionStorage.removeItem(KEY);}catch{/* in-memory token is gone */}
}

function memoryStorage(){
 const values=new Map();
 const methods={get length(){return values.size;},key:i=>[...values.keys()][i]??null,
  getItem:key=>values.get(String(key))??null,setItem:(key,value)=>{values.set(String(key),String(value));},
  removeItem:key=>{values.delete(String(key));},clear:()=>values.clear()};
 return new Proxy(methods,{ownKeys:()=>[...values.keys()],getOwnPropertyDescriptor:(_target,key)=>values.has(key)?{enumerable:true,configurable:true}:undefined});
}
const local=memoryStorage(),tab=memoryStorage();
export const browserStorage=()=>previewMode?local:globalThis.localStorage;
export const tabStorage=()=>previewMode?tab:globalThis.sessionStorage;
