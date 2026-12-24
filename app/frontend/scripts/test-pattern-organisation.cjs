// Extends the maintained library journey: actual folder selection and a partial
// batch send are widget failures that the per-request backend tests cannot catch.
const assert=require('node:assert/strict');
module.exports=async function organisation({page,api,send,library,pattern,step,shot,facts,open,browser,member}){
 const box=()=>page.locator('.project-dialog[role=dialog]:not([inert])').last();
 const folder=()=>page.locator('[data-pattern-folders]');
 await step('folders select their contents, preserve the source, and share full patterns after choosing an audience',async()=>{
  await page.setViewportSize({width:1280,height:900});await library(page);
  await folder().getByRole('button',{name:'New folder',exact:true}).click();
  await box().getByLabel('Folder name',{exact:true}).fill('Holiday plans');await box().locator('button[type=submit]').click();await box().waitFor({state:'hidden'});
  await page.getByRole('checkbox',{name:'Select Tiny whale',exact:true}).check();
  await page.getByRole('checkbox',{name:'Select Square',exact:true}).check();
  await folder().getByRole('button',{name:'Move to folder',exact:true}).click();await box().locator('select').selectOption({label:'Holiday plans'});
  await box().locator('button[type=submit]').click();await box().waitFor({state:'hidden'});
  const tile=folder().locator('.pattern-folder',{hasText:'Holiday plans'});await tile.getByText('2',{exact:true}).waitFor();await tile.locator('button').click();
  await page.waitForFunction(()=>document.querySelectorAll('.recipe-card').length===2);
  assert.deepEqual((await page.locator('.recipe-card-title').allTextContents()).sort(),['Square','Tiny whale']);
  await pattern(page,'Tiny whale');await library(page);await tile.waitFor();
  await page.waitForFunction(()=>document.querySelectorAll('.recipe-card').length===2);
  // On a phone, whole folders are ticked in the Folders action (ST-135), not in a row of folder tiles.
  await page.setViewportSize({width:390,height:844});await folder().locator('[data-folder-actions]').click();await box().getByRole('checkbox',{name:'Select Holiday plans',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('.pattern-folder input')?.checked);await page.keyboard.press('Escape');await box().waitFor({state:'hidden'});
  await folder().locator('[data-pattern-selection]').waitFor();assert.equal(await page.locator('.recipe-card-check input:checked').count(),2);
  assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth+1));await shot(page,'folders-selection-phone');
  // 6821760: on a phone the selection's actions wait in its own menu (ST-173).
  await folder().locator('[data-selection-menu]').click();await folder().getByRole('button',{name:'Share in a post',exact:true}).click();
  // The choices for each pattern wait under More options since ee596c2 (a stale step, fixed with ST-157).
  await box().locator('.sharing-options > summary').click();
  await box().locator('.bulk-pattern-list select').first().waitFor();
  await page.waitForFunction(()=>document.querySelectorAll('.bulk-pattern-list article').length===2);
  for(const select of await box().locator('.bulk-pattern-list select').all())await select.selectOption('own_work');
  await box().locator('button[type=submit]').click();await box().locator('[data-audience-choice]').waitFor();
  await box().locator('[data-audience-select]').selectOption('public');await box().locator('[data-post-body]').fill('Two patterns for winter');
  await box().locator('button[type=submit]').click();await box().getByText('These files will go with your post.',{exact:false}).waitFor();
  await shot(page,'folders-post-preview-phone');await box().locator('button[type=submit]').click();await box().waitFor({state:'hidden'});
  const post=(await api(page,'GET','/api/social/timeline')).posts.find(row=>row.body==='Two patterns for winter');assert(post);assert.equal(post.patterns.length,2);
  facts.organisation={post:post.id,folder:(await api(page,'GET','/api/pattern-folders')).folders.find(row=>row.name==='Holiday plans').id};
  const other=await open(browser,member);const seen=await api(other,'GET','/api/social/posts/'+post.id);assert.equal(seen.patterns.length,2);
  const pdf=seen.patterns.find(row=>row.files.some(file=>file.media_type==='application/pdf')),file=pdf.files.find(file=>file.media_type==='application/pdf');
  const response=await send(other,'GET',`/api/social/posts/${post.id}/patterns/${pdf.id}/files/${file.id}`);assert(response.ok());assert((await response.body()).subarray(0,4).equals(Buffer.from('%PDF')));
  await other.context().close();
 });
 await step('a partial batch send retries only the remaining pattern and keeps folder names private',async()=>{
  await page.setViewportSize({width:1280,height:900});await folder().getByRole('checkbox',{name:'Select Holiday plans',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('.pattern-folder input')?.checked);
  await folder().getByRole('button',{name:'Send to someone',exact:true}).click();
  await box().locator('input:not([type=checkbox])').fill(member.username);await box().locator('button[type=submit]').click();
  await box().getByRole('button',{name:'Send patterns',exact:true}).waitFor();let accepted=0,release=false;
  const intercept=async route=>{if(!release&&accepted>=1){await route.fulfill({status:400,contentType:'application/json',body:JSON.stringify({detail:{code:'invalid_request',message:'Invented retry check'}})});return;}accepted++;await route.continue();};
  await page.route('**/api/shares',intercept);await box().locator('button[type=submit]').click();await box().getByText('Sent 1 of 2 patterns.',{exact:true}).waitFor();await box().getByRole('alert').waitFor();
  release=true;await box().locator('button[type=submit]').click();await box().waitFor({state:'hidden'});await page.unroute('**/api/shares',intercept);
  const made=(await api(page,'GET','/api/shares')).shares.filter(row=>row.to===member.username);assert.equal(made.length,2);assert.equal(accepted,2);
  const other=await open(browser,member),received=await api(other,'GET','/api/shared');assert.equal(received.shared.length,2);assert(!JSON.stringify(received).includes('Holiday plans'));await other.context().close();
  await folder().getByRole('button',{name:'Manage folders',exact:true}).click();await box().getByRole('button',{name:'Rename Holiday plans',exact:true}).click();
  await box().getByLabel('Folder name',{exact:true}).fill('Winter makes');await box().locator('button[type=submit]').click();await box().getByRole('button',{name:'Rename Winter makes',exact:true}).waitFor();
  await box().locator(':scope>header>.project-icon-button').click();await folder().locator('.pattern-folder',{hasText:'Winter makes'}).waitFor();
 });
};
