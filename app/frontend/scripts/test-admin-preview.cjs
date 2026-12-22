// A server-only permission check cannot catch sharing the normal tab's browser
// storage, a popup retaining its secret URL, or showing the administrator's view.
const assert=require('node:assert/strict');
module.exports=async function preview({page,api,step,shot,library,open,browser,member}){
 await step('an administrator previews a member in an isolated read-only tab and safely returns',async()=>{
  await page.setViewportSize({width:1280,height:860});await library(page);
  const other=await open(browser,member),person=await api(other,'GET','/api/auth/me');
  await api(other,'PUT','/api/auth/settings',{theme:'dark'});
  const privatePattern=(await api(other,'GET','/api/recipes')).recipes[0];assert(privatePattern);
  const admin=await api(page,'GET','/api/auth/me');
  await page.evaluate(()=>localStorage.setItem('preview-preserved-check','ordinary tab'));
  const snapshot=async()=>page.evaluate(()=>new Promise((resolve,reject)=>{
   const opening=indexedDB.open('stitch-studio');opening.onerror=()=>reject(opening.error);
   opening.onsuccess=()=>{const db=opening.result;const names=[...db.objectStoreNames],result={};
    const tx=db.transaction(names,'readonly');for(const name of names){const r=tx.objectStore(name).getAll();r.onsuccess=()=>{result[name]=r.result;};}
    tx.oncomplete=()=>{db.close();resolve(JSON.stringify(result));};tx.onerror=()=>reject(tx.error);
   };
  }));
  await page.locator('.desktop-nav-item:visible',{hasText:'My Account'}).click();
  await page.locator('[data-settings-section=users]:visible').click();
  const account=page.locator('[data-members]>li',{has:page.getByText(member.username,{exact:true})});
  await account.locator('summary').click();
  const before=await snapshot();
  const created=page.waitForEvent('popup');await account.getByRole('button',{name:'View as user',exact:true}).click();
  const tab=await created;tab.setDefaultTimeout(15000);await tab.locator('[data-admin-preview] .app-shell').waitFor();
  assert.equal(new URL(tab.url()).pathname,'/admin-preview.html');assert.equal(new URL(tab.url()).hash,'');assert.equal(await tab.evaluate(()=>document.documentElement.dataset.theme),'dark');
  assert.match(await tab.locator('.admin-preview-banner').innerText(),new RegExp(member.username));
  assert.equal(await tab.locator('[data-settings-section=users]').count(),0);
  const shown=await tab.evaluate(async()=>{const saved=JSON.parse(sessionStorage.getItem('stitch_admin_preview'));return(await fetch('/api/auth/me',{headers:{'X-Session-Token':saved.token}})).json();});
  assert.equal(shown.id,person.id);assert.equal(shown.is_admin,false);
  const refused=await tab.evaluate(async()=>{const saved=JSON.parse(sessionStorage.getItem('stitch_admin_preview'));return(await fetch('/api/auth/settings',{method:'PUT',headers:{'X-Session-Token':saved.token,'Content-Type':'application/json'},body:JSON.stringify({theme:'light'})})).status;});
  assert.equal(refused,403);assert.equal((await api(other,'GET','/api/auth/me')).theme,'dark');
  await tab.setViewportSize({width:390,height:844});
  await tab.locator('[data-workshop-section=recipes]').count()||await tab.locator('.mobile-nav-item-main').nth(1).click();
  await tab.locator('[data-workshop-select]').selectOption('recipes');   // ST-135: a phone chooses the section from a labelled list
  await tab.locator('.recipe-card-title',{hasText:privatePattern.title}).click();
  // ST-157: the pattern opens to its own pages; the first one must show real ink in the read-only preview.
  await tab.locator('[data-reading-page] img').first().waitFor();
  await tab.waitForFunction(()=>{const image=document.querySelector('[data-reading-page] img');if(!image?.complete||!image.naturalWidth)return false;const canvas=document.createElement('canvas');canvas.width=image.naturalWidth;canvas.height=image.naturalHeight;canvas.getContext('2d').drawImage(image,0,0);const pixels=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;for(let i=0;i<pixels.length;i+=4)if(pixels[i+3]>200&&pixels[i]+pixels[i+1]+pixels[i+2]<240)return true;return false;});
  await shot(tab,'phone-admin-preview');
  assert.equal(await snapshot(),before,'preview must not read target work into the normal admin database');
  assert.equal(await page.evaluate(()=>localStorage.getItem('preview-preserved-check')),'ordinary tab');
  assert.equal((await api(page,'GET','/api/auth/me')).id,admin.id);
  await tab.getByRole('button',{name:'Return to my account',exact:true}).click();
  await tab.locator('[data-admin-preview]').waitFor({state:'detached'});await tab.locator('.app-shell').waitFor();
  assert.equal(await tab.evaluate(()=>sessionStorage.getItem('stitch_admin_preview')),null);
  await tab.close();await other.context().close();await page.evaluate(()=>localStorage.removeItem('preview-preserved-check'));
  await library(page);
 });
};
