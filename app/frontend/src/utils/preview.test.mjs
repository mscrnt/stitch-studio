import {test} from 'node:test';
import assert from 'node:assert/strict';

test('the preview isolates browser work and media credentials while the ordinary tab keeps its storage',async()=>{
 const names=['location','history','localStorage','sessionStorage'];const old=names.map(name=>Object.getOwnPropertyDescriptor(globalThis,name));
 const storage=()=>{const rows=new Map();return {getItem:k=>rows.get(k)??null,setItem:(k,v)=>rows.set(k,String(v)),removeItem:k=>rows.delete(k),rows};};
 const local=storage(),tab=storage();local.setItem('unsent-admin-work','kept');tab.setItem('ordinary-return','kept');
 const token='preview.'+'a'.repeat(43),id='12345678-1234-1234-1234-123456789012';let replaced;
 try{
  globalThis.localStorage=local;globalThis.sessionStorage=tab;
  globalThis.location={pathname:'/',origin:'https://studio.test',hash:''};
  const normal=await import('./preview.mjs?ordinary');assert.equal(normal.browserStorage(),local);
  assert.equal(normal.previewUrl('/api/file'),'/api/file');
  globalThis.location={pathname:'/admin-preview.html',origin:'https://studio.test',hash:'#'+new URLSearchParams({token,id})};
  globalThis.history={replaceState:(_a,_b,url)=>{replaced=url;}};
  const preview=await import('./preview.mjs?preview');
  assert.equal(replaced,'/admin-preview.html');assert.equal(preview.previewToken(),token);
  assert.notEqual(preview.browserStorage(),local);assert.notEqual(preview.tabStorage(),tab);
  assert.equal(preview.browserStorage().getItem('unsent-admin-work'),null);
  preview.browserStorage().setItem('unsent-admin-work','preview change');
  preview.tabStorage().setItem('ordinary-return','preview change');
  assert.deepEqual(Object.keys(preview.browserStorage()),['unsent-admin-work']);
  assert.equal(local.getItem('unsent-admin-work'),'kept');assert.equal(tab.getItem('ordinary-return'),'kept');
  assert.match(preview.previewDatabase,/^stitch-preview-/);
  assert.equal(new URL(preview.previewUrl('/api/file'),'https://studio.test').searchParams.get('token'),token);
  assert.equal(preview.previewUrl('https://other.test/file'),'https://other.test/file');
  preview.clearPreview();assert.equal(preview.previewToken(),'preview.invalid');
  assert.equal(tab.getItem('ordinary-return'),'kept');assert.equal(tab.getItem('stitch_admin_preview'),null);
 }finally{names.forEach((name,i)=>old[i]?Object.defineProperty(globalThis,name,old[i]):delete globalThis[name]);}
});
