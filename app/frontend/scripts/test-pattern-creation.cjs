// The existing import browser tests cannot catch losing authored fields when
// moving through a new wizard, nor a double creation after a lost answer.
const assert=require('node:assert/strict');
module.exports=async function creation({page,api,library,startImport,step,shot}){
 await step('write a private pattern on a phone, keep fields between stages, and retry a lost creation answer once',async()=>{
  await library(page);await page.setViewportSize({width:390,height:844});
  await startImport(page);
  const wizard=page.locator('.iw-modal');
  // A phone chooses the way from a labelled list (ST-135); a wide screen has a button for each.
  const way=async label=>{const choice=wizard.locator('[data-import-way-select] select');await choice.waitFor({state:'attached'});if(await choice.isVisible())await choice.selectOption({label});else await wizard.getByRole('button',{name:label,exact:true}).click();};
  await way('Write your own');
  const form=wizard.locator('.create-pattern');
  await form.getByLabel('Pattern name',{exact:true}).fill('My own soft square');
  await form.getByLabel('Creator (optional)',{exact:true}).fill('Invented maker');
  await form.getByLabel('Creator (optional)',{exact:true}).press('Enter');
  await form.getByLabel(/^Sizes/).fill('S, M');
  await form.getByLabel('Yarn and other supplies',{exact:true}).fill('Soft blue cotton');
  await form.getByRole('button',{name:'Next',exact:true}).click();
  await form.getByLabel('Section name (optional)',{exact:true}).fill('The square');
  await form.getByLabel(/^Instructions/).fill('Make a ring and work into it.\nKeep the yarn loose.\n\nRepeat until it fits.');
  await way('Files');
  await way('Write your own');
  assert.match(await form.getByLabel(/^Instructions/).inputValue(),/Keep the yarn loose/);
  await form.getByRole('button',{name:'Next',exact:true}).click();
  await form.getByRole('button',{name:'Back',exact:true}).click();
  assert.match(await form.getByLabel(/^Instructions/).inputValue(),/Keep the yarn loose/);
  await form.getByRole('button',{name:'Next',exact:true}).click();
  await shot(page,'phone-authored-preview');
  let requests=0,lost=0,release=false;const bodies=[];
  await page.route('**/api/pattern-authoring',async route=>{
   if(route.request().method()!=='POST')return route.continue();
   requests++;bodies.push(route.request().postDataJSON());
   const response=await route.fetch();if(!release&&lost++<9){await route.abort('connectionreset');return;}await route.fulfill({response});
  });
  await form.getByRole('button',{name:'Create my pattern',exact:true}).click();
  await form.getByRole('alert').waitFor();release=true;await form.getByRole('button',{name:'Create my pattern',exact:true}).click();
  await form.getByRole('heading',{name:'Your pattern is ready',exact:true}).waitFor({timeout:60000});
  assert(requests>=2);for(const body of bodies)assert.deepEqual(body,bodies[0],'a lost reply must keep the same creation request');await page.unroute('**/api/pattern-authoring');
  const patterns=await api(page,'GET','/api/recipes?search=My%20own%20soft%20square');assert.equal(patterns.total,1);
  const id=patterns.recipes[0].id;
  await form.getByRole('button',{name:'Open my pattern',exact:true}).click();await wizard.waitFor({state:'hidden'});
  await page.locator('[data-native-reader]').waitFor();
  await page.getByText('Written in Stitch Studio',{exact:false}).waitFor();
  assert.match(await page.locator('[data-native-reader]').innerText(),/Keep the yarn loose/);
  await page.locator('[data-native-materials] summary').click();
  await page.locator('[data-native-materials]').getByText('Soft blue cotton',{exact:true}).waitFor();
  await shot(page,'phone-authored-reader');
  await library(page);await api(page,'DELETE','/api/recipes/'+id,{keep_projects:true});
  await page.setViewportSize({width:1280,height:860});
 });
};
